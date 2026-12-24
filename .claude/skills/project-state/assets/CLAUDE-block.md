<!-- project-state:begin -->
## Working agreement (project-state)
- Session state lives in `.claude/state/STATE.md`, loaded automatically at session start. Decisions and rejected options live in `.claude/state/DECISIONS.md`. The project's own instructions (CLAUDE.md, or the steering files in Kiro) win any conflict with them.
- Update STATE.md at each milestone: a task finished (with its verification evidence), a decision made, a plan changed, before any irreversible action. Rewrite its blocks to stay within 80 lines and 8,000 characters, and record where a secret lives, never its value.
- When breaking a rule would lose data, leak a secret or do something that cannot be undone, propose a hook or code check for it to the user; prompt wording alone is probabilistic.
<!-- project-state:end -->
