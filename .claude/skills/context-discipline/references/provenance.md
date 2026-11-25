# Provenance and conflicting sources

## Claim-to-source record [CCAR 19]

Each claim keeps:

- the claim text
- the identifiers of every source that supports it, stable across edits and moves (`path@<sha>:line`, URL, document id)
- optionally, a confidence per source

Place the pointer next to the claim. A closing source list says which sources exist, not which sentence came from which; accept it only for low-stakes output where review time is short.

## Labeling inputs [CCAR 13]

- Markup, source id, an index per document, and naming a document ("document 2") when only some should inform the answer, since vague references cause output bleed: step 3 of Write a prompt in `.claude/skills/prompt-craft/SKILL.md`; open it when assembling several documents.

## Verify

- Check a risk-weighted sample of claims against their pointers; follow the pointer, read the passage, judge whether it supports the claim. [CCAR 19]
- For high-stakes output, check every citation before finalising. A fabricated citation has a plausible title, author and date; the document either does not support the claim or does not exist.
- A self-reported confidence is the model's opinion. Trust it only after comparing it with known correct answers; re-check after a prompt or model change. [CCAR 19]

## Conflicts [CCAR 19]

1. **Detect before synthesising**: find passages on the same topic, then test whether one contradicts the other.
2. **Annotate**: "Source A says the policy changed in 2022; Source B says 2019; unresolved." Averaging two claims into a vague middle, or silently picking one, hides the choice from the reader.
3. **Resolve with a stated rule**:
   - prefer newer: facts that evolve (versions, prices, regulations)
   - prefer authoritative: fix the source hierarchy in advance (official standard over blog)
   - escalate to the user: when neither rule settles it and the stakes are high
4. **Log** the conflicting claims with their source ids, the rule applied, the claim chosen and the one discarded, so a later reader sees a decision, not false consensus.

Where to show it, by stakes: inline beside the claim for high stakes, a footnote or collapsible note for medium, a closing conflict summary for a full-document review.

Repo facts: when a state note or doc disagrees with code, git or config, report the disagreement and apply the precedence `.claude/skills/project-state/SKILL.md` states (What belongs where: git, code and config are the source of truth for what they say; CLAUDE.md wins any conflict with the state files) instead of picking silently.
