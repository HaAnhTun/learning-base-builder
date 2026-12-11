# Project state
updated: 2026-12-11
head: 61e168a

## Goal & scope
Personal Claude Code skills lab: the user creates, tests and keeps their own skills here. Every skill is a real folder in `.claude/skills/<skill>/` (groups only in README: academy: udemy-learning; documents: docs-to-md, docs-to-md-exe; agent-workflow: project-state, agent-orchestration, context-discipline, prompt-craft); `scripts/link_skills.py <name>` junctions a skill into `~/.claude/skills/`. The former Learning Base Builder (Udemy engine) is now the academy skill udemy-learning; AI extraction and the Claude-skill exporter stay removed on purpose.

## Current state
2026-12-09 (committed 61e168a): domain folders dropped at the user's request, all skills flat in .claude/skills (tracked). User-level junctions: docs-to-md, docs-to-md-exe, project-state (old copies backed up to ~/.claude/skills-backup/). project-state hooks: repo `.claude/settings.json` calls `.claude/skills/project-state/scripts/state_hook.py`; user hooks call `~/.claude/skills/project-state/...` (a link). Benchmark harness in `tests/bench/`.

## In progress
- 2026-12-11: project-state per-session Stop tracking (uncommitted; `--track`); repo + user settings updated (backup ~/.claude/settings.json.bak-2026-12-11). Kiro profile: `install.py --kiro` (stop nudge via stderr, cannot block; untested in real Kiro). Verified: pytest 296 passed; CLI runs ok. Cost ~0.3 s/Edit, ~0.6 s/Bash.
- docs-to-md / docs-to-md-exe: .pptx support and trigger keywords committed as cf7a3e3; layout fixes in 7280e13 + 2d8ff60; all pushed to origin/master. Branch add-docs-to-md-skills was fully merged and deleted (2026-12-08). (decision in DECISIONS.md) ~/.claude/skills entries are links to .claude/skills/ (no re-sync). Still open: AGPL vs MIT; silent excepts. 2026-12-11 xlsx bug hunt (3 subagents) then fixed (uncommitted): ~25 Excel/CLI bugs, tests/test_excel_fixes.py, exe rebuilt (same pinned libs). Verified: docs-to-md 52 passed, root 273 passed; 16 real cresco xlsx: coverage 99.7% -> 100%, table glued to text 127 -> 0, exe output == Python output; an independent verifier subagent re-ran all repros (3 regressions + rounding found, fixed, re-checked). Heuristics in DECISIONS.md.
- 2026-12-08: .pptx layout fixes: generator default titles fall back to the filename; title-less slides take the first top-third text as title; footers dropped (footer/number/date placeholders, bottom-15% short text equal to the slide number or repeated on >= half the slides); XY-cut reading order (columns first, adjacent multi-column rows merged). Bug found on the way: PptxGenJS writes duplicate shape_ids, so shapes are matched by XML element. Verified: pytest 13 passed; real deck 221/221 runs kept, exe output == Python output; 25 cresco decks: only the repeated copyright footer (110) and 3 date placeholders dropped; exe 248/248. Exe rebuilt and both folders re-synced to ~/.claude/skills. Committed.
- 2026-12-09: Skills lab layout (decision in DECISIONS.md): one flat .claude/skills/ (domain folders of 2026-12-08 dropped); scripts/link_skills.py only links to ~/.claude/skills; udemy docs, sample/ and old README live in .claude/skills/udemy-learning; new root README and a repo section in CLAUDE.md. Verified: pytest 273 passed + docs-to-md 13 passed; user junctions repointed (--status). Committed 61e168a.
- 2026-12-08: project-state is user-level too (decision in DECISIONS.md): ~/.claude/skills/project-state + user hooks `--user` in ~/.claude/settings.json; folders without state get a one-time offer, declines go to ~/.claude/project-state/optout.txt. Verified: 254 tests pass (7 new); real hook command silent in this repo, offers in a fresh folder, silent after optout. Uncommitted. ~/.claude/skills/project-state is now a link, so no re-sync.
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

## Open questions
- Where the three knowledge skills should finally live (project-state is now user-level too; plugin still possible).
- Whether to keep the 14-day / 30-commit staleness limits (my defaults, not user-specified).

## Constraints & gotchas
- Code comments English; CLI messages and project docs Vietnamese. Skills are English; replies to the user Vietnamese.
- `config.local.yaml` holds the Udemy token: never grep or print it.
- Interactive sessions hold project hooks back until the workspace trust dialog is accepted; `claude -p` and the SDK run them without it. additionalContext is capped at 10,000 chars.
- Ask decisions with AskUserQuestion, not chat lists.

## Last session
2026-12-09: layout flattened; nested .claude/skills/<domain>/<skill> tested and rejected (user keeps flat). Integration grilling settled (Q1-Q11), audit and ownership consolidation done, benchmark harness, Stage A and the hard baseline run; the locked rule says build nothing for orchestration. Left: final report to the user and their decision.
First thing next: layout committed (61e168a); user-level skills are junctions (scripts/link_skills.py <name>), no manual syncing.
