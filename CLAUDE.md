# CLAUDE.md

## This repo: personal Claude Code skills

This repo is where the user creates, tests and keeps their personal Claude Code skills.

- Every skill is a real folder `.claude/skills/<skill>/` (tracked in git); edit skills there. Claude Code reads skills one level deep only, so never nest folders under `.claude/skills/`; the groups (academy, documents, agent-workflow) exist only in README.md.
- `~/.claude/skills/<skill>` entries for this repo's skills are links made by `python scripts/link_skills.py <name>`: editing here is live at user level, never copy a skill there.
- A skill's `name` equals its folder name (`tests/test_skills_frontmatter.py` checks it).
- Keep a skill self-contained: its scripts, tests, requirements and docs live in its folder. Runtime data and secrets stay in the user's work folder, never in the skill folder (udemy-learning: `data/`, `config.local.yaml` with the Udemy token, never read or print it).
- Tests: `python -m pytest` from the root; `python -m pytest .claude/skills/docs-to-md/tests` separately.
- Languages: skills and code comments in English; README and docs in Vietnamese; replies to the user in Vietnamese.

## Coding guidelines

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

<!-- project-state:begin -->
## Working agreement (project-state)
- Session state lives in `.claude/state/STATE.md`, loaded automatically at session start. Decisions and rejected options live in `.claude/state/DECISIONS.md`. The project's own instructions (CLAUDE.md, or the steering files in Kiro) win any conflict with them.
- Update STATE.md at each milestone: a task finished (with its verification evidence), a decision made, a plan changed, before any irreversible action, when a Stop hook asks. Rewrite its blocks to stay within 80 lines and 8,000 characters, and record where a secret lives, never its value.
- Work of more than one step gets a ticket in `.claude/state/tickets/` (project-state skill, mode task), as does work that changes files over more than one turn or may outlive the session, unless it is finished and checked in the same turn. For a ticket, write its goal, done-when and decisions before touching files, note each later decision when it is made, and finish it with evidence.
- When breaking a rule would lose data, leak a secret or do something that cannot be undone, propose a hook or code check for it to the user; prompt wording alone is probabilistic.
<!-- project-state:end -->
