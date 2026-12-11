
## Updating STATE.md
Kiro cannot hold a stop, so a project-state hook error at the end of a turn is the reminder; act on it. Update at each milestone (a task finished, a decision made, a plan changed, before an irreversible action):
1. Re-read `.claude/state/STATE.md` right before writing; another session may have changed it.
2. Rewrite in place only the lines about this session's work. Never drop or rewrite another session's In progress or Next item, and never record work this session did not do.
3. Set `updated:` to today (YYYY-MM-DD) and `head:` to the output of `git rev-parse --short HEAD`.
4. Move finished work to Done as a line starting with its date and ending with its evidence (the command run and its result). Keep the 10 newest Done items (older ones go to `.claude/state/archive/YYYY-MM.md`) and at most 7 Next items.
5. Append to `.claude/state/DECISIONS.md` only a decision that is costly to reverse, would surprise a newcomer and was chosen over real alternatives: date, decision, why, rejected options.
6. Rewrite Last session: what was done, what is half-done, the first thing to do next.
Keep the eight `## ` sections; `python "{script}" check` reports size, structure, freshness and secrets.
