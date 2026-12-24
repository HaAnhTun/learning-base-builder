
## Updating STATE.md
Kiro cannot hold a stop, so a project-state hook error at the end of a turn is the reminder; act on it. Update at each milestone (a task finished, a decision made, a plan changed, before an irreversible action):
1. List, numbered, what this session has to record since its last update: finished tasks (T1..), decisions (D1..), open questions and assumptions (Q1..), half-done work (H1..). The list stays in the session.
2. Re-read `.claude/state/STATE.md` right before writing; another session may have changed it. If it does not exist, do not create it: ask the user whether to run `install.py --kiro` (in the folder of the check script below).
   - In STATE.md add, change or remove only: lines about this session's work outside Last session, whichever session wrote them (keep any part your work does not cover); what steps 3, 4 and 6 require, but ask the user before dropping a Next item your work does not cover; an over-cap cut (below); a correction the user confirmed; removing a secret from any line; a repair under the next rule. Otherwise never record work this session did not do.
   - The session that writes last merges: every other line, in any section, stays as the file has it now, read or not. Put back any your edits took out or changed.
   - Kiro keeps no copy of what you overwrite: replace block by block, never the whole file. If one fails because its lines changed, re-read and redo it.
   - Only when the file is over 80 lines or 8,000 characters, in this order: archive the oldest Done items (step 4); shorten Constraints & gotchas and Current state lines, but only where the repo already holds the content, replacing it with a path; if it is still over, ask the user what to drop.
3. Set `updated:` to today (YYYY-MM-DD) and `head:` to the output of `git rev-parse --short HEAD`. Use `unknown` when that command fails (no git repository or no commit yet).
4. Move finished work to Done as one `- ` line starting with its date and ending with its evidence (the command run and its result). Work whose check failed or was not run is not Done: keep it In progress with `check failed: ...` or `not checked: ...` and the reason. Keep the 10 newest Done items (older ones go to `.claude/state/archive/YYYY-MM.md`) and at most 7 Next items. The archive month is that of the item's own date; append the item there unless it is already there, and only then remove it from STATE.md.
5. Append to `.claude/state/DECISIONS.md` only a decision that is costly to reverse, would surprise a newcomer and was chosen over real alternatives: date, decision, status (active or provisional), why, rejected options. Search DECISIONS.md for the decision first and do not log it twice. A change of mind is a new entry that names the entry it replaces; never edit the old one. An assumption goes to Open questions as `Assumed: ...` with its reason.
6. Rewrite Last session: what was done, what is half-done, the first thing to do next. One entry per session, starting with its date and task: replace only your own, keep another session's entry from today and drop older ones.
7. Run `python "{script}" check` and re-read the changed files. Done when check shows no OVER, `Structure: ok`, no STALE line and `Secrets: none`, and the files show:
   - both header lines are current; evidence on each Done line you wrote; moved items in the archive; your Last session entry current;
   - every step 1 item is in STATE.md or DECISIONS.md, or you can state why it was left out (for a decision, the step 5 conditions);
   - every line you added or changed traces to a step 1 item or is another change step 2 allows; earlier DECISIONS.md entries are unchanged, except a secret;
   - the first two rules of step 2 hold;
   - after an over-cap cut, each shortened line gives a path, and that file holds what was cut.

   Otherwise fix and run this whole step again, at most 3 times, then tell the user what still fails.

Keep the eight `## ` sections. Write where a secret lives in prose, not as `key: value`.
