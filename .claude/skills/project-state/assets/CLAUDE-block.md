<!-- project-state:begin -->
## Working agreement (project-state)
- Session state lives in `.claude/state/STATE.md`, loaded automatically at session start. Decisions and rejected options live in `.claude/state/DECISIONS.md`. The project's own instructions (CLAUDE.md, or the steering files in Kiro) win any conflict with them.
- Update STATE.md at each milestone: a task finished (with its verification evidence), a decision made, a plan changed, before any irreversible action, when a Stop hook asks. Rewrite its blocks to stay within 80 lines and 8,000 characters, and record where a secret lives, never its value.
- Work of more than one step gets a ticket in `.claude/state/tickets/` (project-state skill, mode task), as does work that changes files over more than one turn or may outlive the session, unless it is finished and checked in the same turn. For a ticket, write its goal, done-when and decisions before touching files, note each later decision when it is made, and finish it with evidence.
- When breaking a rule would lose data, leak a secret or do something that cannot be undone, propose a hook or code check for it to the user; prompt wording alone is probabilistic.
<!-- project-state:end -->
