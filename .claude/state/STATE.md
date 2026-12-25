# Project state
updated: 2026-12-25
head: 189db7c

## Goal & scope
Personal Claude Code skills lab: the user creates, tests and keeps their own skills here. Every skill is a real folder in `.claude/skills/<skill>/` (groups only in README: academy: udemy-learning; documents: docs-to-md, docs-to-md-exe; agent-workflow: project-state, agent-orchestration, context-discipline, prompt-craft); `scripts/link_skills.py <name>` junctions a skill into `~/.claude/skills/`. The former Learning Base Builder (Udemy engine) is now the academy skill udemy-learning; AI extraction and the Claude-skill exporter stay removed on purpose.

## Current state
All skills are flat in `.claude/skills/` (tracked, 61e168a); benchmark harness in `tests/bench/`; one branch, master.
project-state hooks: the repo's `.claude/settings.json` calls `.claude/skills/project-state/scripts/state_hook.py`. The user-level links and hooks (`scripts/link_skills.py --status`, `install.py --user-hooks`) are per machine: on the machine of 2026-12-25 only blog-writing is in `~/.claude/skills/`, and `~/.claude/settings.json` has no hooks.

## In progress
- skill-auditor t3 run (2026-12-11, `output/skill-auditor/t3-write-naibu-sekkei-20261211/`, gitignored; not on the machine of 2026-12-25): stopped in round 3, gate FAIL; open F01 F04 F11 F20 F26 (rename) F29 and 6 round-2 conflicts, still unreported to the user.
- blog-writing, not checked: cover.mjs, preview vs backend, the hook in a live session, the two subagents. Minor open: pack --repo takes one root in SKILL.md (Phase 4 allows several); dossier Brief has no project-root row.

## Next
1. Report the t3 open items to the user.
2. Give the user the final report (spec section 12) with the backward-compat notes (escalate-tool wording removed, head resume rule, run-record rule moved) and let them decide whether to add the workflow text to agent-orchestration anyway.
3. A harder, longer benchmark only if real use shows a gap; a sandbox cannot.
4. Watch whether `project-state` earns its keep over a few weeks (stale state? Stop nudges useful?), its new board included.
5. Later: move the skills to user level or a plugin once audited (user's choice).

## Done
- 2026-12-25: project-state board, load and task modes synced from its upgrade and pushed (189db7c); its tests moved to `.claude/skills/project-state/tests/`. Evidence: 521 tests passed, 15 skipped; audit 38 of 39 findings confirmed by re-audit, F13 fixed after it with a test only.
- 2026-12-24: blog-writing audited and fixed with skill-auditor (run `output/skill-auditor/blog-writing-20261224/`; 36 findings, 35 confirmed by re-audit, the last 2 small gaps fixed after without re-audit). APPLIED, committed (c0b69b2), merged into master (fast-forward), branch fix-blog-writing deleted; pushed to origin/master (46de133). ~/.claude/skills/blog-writing now a link (old copy in ~/.claude/skills-backup/); machine paths in ~/.claude/blog-writing.config. Verified: regress + self-test pass via the link, frontmatter 9 passed.
- 2026-12-24: docs-to-md and docs-to-md-exe audited and fixed (592843c; 19 + 15 findings, output/skill-auditor/docs-to-md{,-exe}-20261224/), exe rebuilt: both gates PASS, 499 tests passed, 248 real documents compared old/new exe without regression. --shapes not run with Excel.
- 2026-12-24: one local branch, master: flow-load fast-forwarded, both old branches deleted, origin's blog-writing commit merged (b2f4d4a), not pushed. Evidence: git branch -a, frontmatter tests 9 passed.
- 2026-12-24: project-state audited and fixed (2cabb6e; 41 findings, 5 rounds, output/skill-auditor/project-state-20261224/): gate PASS, 391 tests passed; write guard on for all projects (user settings, .bak beside), refused a fake secret live.
- 2026-12-23: skill-auditor overload prediction (438eb5f; docs/superpowers/specs/2026-12-23-*): flow map, flow.md, item WF-13. Evidence: 346 tests passed; t3 map 76 steps, 13 high.

## Open questions
- Where the three knowledge skills should finally live (project-state is now user-level too; plugin still possible).
- Whether to keep the 14-day / 30-commit staleness limits (my defaults, not user-specified).
- docs-to-md: AGPL vs MIT licence; silent excepts (listed as open on 2026-12-11, not rechecked since).
- project-state in Kiro (`install.py --kiro`) is untested in a real Kiro.

## Constraints & gotchas
- Code comments English; CLI messages and project docs Vietnamese. Skills are English; replies to the user Vietnamese.
- `config.local.yaml` holds the Udemy token: never grep or print it.
- Interactive sessions hold project hooks back until the workspace trust dialog is accepted; `claude -p` and the SDK run them without it. additionalContext is capped at 10,000 chars.
- Ask decisions with AskUserQuestion, not chat lists.

## Last session
2026-12-25, project-state upgrade synced and this file tidied: finished work moved to `archive/`, open points kept. Nothing half-done. First thing next: Next 1 (t3 open items).
