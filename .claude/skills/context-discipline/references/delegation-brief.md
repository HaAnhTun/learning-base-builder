# Delegation brief for discovery

Brief template and prompt wording: open `.claude/skills/prompt-craft/SKILL.md` (Subagent brief) when filling the template. Whether to delegate and the spot-check: SKILL.md step 3.

## Scope and stop inputs

- Scope: directories or file types to search, and which to ignore.
- Stop condition: when to return what it has instead of searching on.
- Pass the facts that bear on the question from the fact block and nothing more; what the subagent inherits depends on the spawn mode (SKILL.md step 3.1).

## Return contract [CCAR 18]

- Default shape: file path, line number, brief summary, plus the status and error fields of the handback contract in `.claude/skills/agent-orchestration/SKILL.md` section 3 (open it when writing the brief). Enough to act on, nothing the parent did not ask for.
- Fill the template's length bound with a small fixed shape; an uncapped answer carries the verbosity back into the parent.
- Findings the parent will cite later carry a stable source id (document id, URL, commit id, or `path@<sha>:line`), so provenance survives the hand-off. [CCAR 19]

## Failure modes, all caused by an under-specified brief [CCAR 18]

| Failure | Cause | Fix in the brief |
| --- | --- | --- |
| Wall-of-text return | No return shape or cap | Add shape and cap |
| Scope creep: extra findings nobody asked for | No scope or stop condition | Add scope and stop condition |
| Blind trust: errors flow downstream | Result used unchecked | Spot-check the finding you will act on (SKILL.md step 3.4) |
