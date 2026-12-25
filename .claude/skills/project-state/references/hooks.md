# Hooks

Open this when a hook blocked a stop, denied a write or cut the injected state, or to say what a hook does.

`scripts/state_hook.py` is the one hook script; `install.py` registers it. `python ${CLAUDE_SKILL_DIR}/scripts/state_hook.py check` prints the line and character caps, structure, freshness, board and secret findings on demand.

Contents: session start · stop · before a write · before compaction · limits.

## Session start

Injects STATE.md into the context.

- Flags it STALE when it is older than 14 days or more than 30 commits behind.
- Adds a NOTE with the newest commit subjects when HEAD is ahead of `head:`, or a NOTE that `head:` is not an ancestor of HEAD.
- Past 8,000 characters it cuts the Done body first, then Current state and Goal & scope, then the end of the longest other section, and names each cut in a closing note. Last session is cut only if the rest cannot fit.

## Stop

Blocks once per session when STATE.md is over 80 lines or 8,000 characters, fails the structure check, or project files changed after it (deletions too), in the working tree or in commits since `head:`. The state directory and `.claude/worktrees` are ignored.

Installed hooks add per-session tracking (`session-start --track` plus PreToolUse/PostToolUse `track-bash`/`track`), so with several sessions on one project Stop names only the files this session changed after its own last STATE.md write.

While a Markdown file under `.claude/state/` holds a secret, it blocks at the end of every turn, but only once per chain of stop-hook continuations (`stop_hook_active` ends the chain). Remove the value at the first block.

## Before a write

An Edit, Write or MultiEdit under `.claude/state/` is denied, with the right action in the reason, when:

- the new text holds a secret;
- it writes STATE.md with Write, or would create it;
- it is a Write over an existing DECISIONS.md or archive file;
- it edits DECISIONS.md or an archive file and `new_string` does not hold `old_string`, unless the replaced lines hold a secret;
- it edits STATE.md and removes a Done item that no file in `archive/` holds (`STATE.prev.md` does not count). A new item with the same date or text counts as the old one reworded, and an item whose text stands in another section has only moved (back to In progress); an item that is unfilled or holds a secret need not be archived.

Before an edit of STATE.md that it allows, the hook copies a version this session did not write last to `.claude/state/archive/STATE.prev.md` for restoring (not when that version holds a secret).

## Before compaction

PreCompact tells the summary to keep the state.

## Limits

- A write through Bash is neither denied nor preceded by a copy; only the Stop scan sees it.
- In Kiro the hook runs before shell commands only, so writes are never denied; Kiro has no PreCompact and cannot block a stop. There the update rules rest on their text.
- Hooks fail open: an erroring or timed-out hook lets the write or the stop go on, so keep secrets out of state files yourself.
