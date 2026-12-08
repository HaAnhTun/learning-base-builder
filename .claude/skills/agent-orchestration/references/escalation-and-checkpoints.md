# Escalation and checkpoints

Open from SKILL.md section 6 or 7 when writing an approval request, choosing a review mode, or saving or resuming state for interrupted work.

## Triggers

The policy is in SKILL.md section 6. Each trigger is a condition the agent can check.
- Policy trigger: an action on the deny list escalates; an action off the allow list escalates. Hold irreversible or financial paths with code as well.
- Failure trigger: count tool errors and validation rejections; at the retry cap, escalate with a log of attempts.
- Explicit tool: give the agent an `escalate` or `request_review` tool that logs decision, context and reason in one structured call.
- Subagent trigger: return status `needs_decision` (SKILL.md section 6) with the payload below in one structured result.
- Tune thresholds from observed escalation rates: constant escalation makes reviewers stop reading; no escalation ships unreviewed output.

## Escalation payload

Build it for the receiver, as defined fields.
- Conversation summary: compressed account up to the trigger.
- Triggering question, verbatim.
- What was tried: a log of tool calls, validations and retries with results.
- Suggested next step, even an uncertain one.
- For approvals add: the decision required as one answerable question; what follows from approve and from reject; the deadline and what happens at timeout.

## Sync or async review

- Synchronous: halt until approved. Use when nothing else can proceed without the decision.
- Asynchronous: queue the request, continue independent branches, and track what is pending (kept where section 2 of SKILL.md puts the plan).
- Define the timeout threshold and timeout action (escalate further, abort, or apply a safe default) before deploying.

## Routing and loop closure

- The orchestrator routes the payload: human reviewer for judgment or authority a model should not exercise; specialist agent for another domain; a more capable model when the limit was capability.
- Close the loop: append the reviewer's answer and notes to the context the agent escalated from, then resume from the saved state.
- Log trigger type, payload, destination and resolution; one trigger causing most escalations points at a threshold or allow-list gap.
- On resume, start at the first incomplete phase; the persisted state is the source of truth.

## Checkpoint design

- Save at the end of each phase. Save after every step when steps are expensive to rerun, have external side effects, or cannot be retried idempotently.
- Write the checkpoint before an irreversible action in the next phase, so a restart cannot replay it.
- Contents: phase marker, outputs later phases depend on, original task inputs, timestamp, and an environment fingerprint for version checks (here: the repo head).
- In this repo the contents map onto STATE.md (`.claude/skills/project-state/SKILL.md`; open it when writing the checkpoint): phase marker to In progress; large intermediate outputs to files, with their path recorded in In progress; Done only when a milestone finishes; original inputs to Goal & scope, timestamp to `updated:`, fingerprint to `head:`.
- Resume: look for a checkpoint first; verify it (phase marker present; head check below); skip completed phases; continue at the first incomplete one. Partial coverage: resume from what it covers and flag the gap.
- Head check: `head:` equals `git rev-parse --short HEAD`, or is an ancestor of HEAD at most 30 commits behind (the STALE limit the project-state hook applies; `.claude/skills/project-state/SKILL.md` owns the number). Read `git log --stat <head>..HEAD`: a commit that touches what the next step depends on counts as a change (next bullet). Not an ancestor, or more than 30 behind: flag it and wait for a decision.
- When the document, resource or config changed since the save, flag the conflict and wait for a decision.
- State that must survive truncation or session end goes to an external store (here: `.claude/state/`). Pruning state: `.claude/skills/project-state/SKILL.md` (open it when STATE.md nears its line cap or Done items age out); trimming a long run or a handoff fact block: `.claude/skills/context-discipline/SKILL.md` (open it when the run needs trimming).
