# Multi-turn work

Cross-session carry-forward (decisions, constraints, task state) lives in `.claude/skills/project-state/SKILL.md`; open it when a decision, constraint or task state must carry to a later session. For drift, noise or a reset of the window, open `.claude/skills/context-discipline/SKILL.md` section 6 (Fight drift). This file covers the prompt side of dialogue inside one session.

## When dialogue beats one prompt

Use turns when the task is ambiguous, when the final output depends on intermediate results, when a human approves one step before the next, or when length creates context pressure. [CCAR 14]

## Clarifying turn

1. Acknowledge what was understood. [CCAR 14]
2. Ask one question about the ambiguity most likely to produce wrong output. [CCAR 14]
3. Say what happens once it is answered. [CCAR 14]

Take the answers the context already gives, and ask only what it cannot answer. [CCAR 14]
Done when one specific question was asked and nothing inferable was asked. [CCAR 14]

## Turn sequences and refinement

- Map what each step needs from the previous one; that map is the turn structure. One goal per turn, short instructions limited to the current step. [CCAR 14]
- Pass the prior output forward explicitly (quote it or refer to it); the model does not carry why it wrote it. [CCAR 14]
- Refinement: draft from the specification; targeted feedback on a named aspect ("the opening paragraph is too abstract, lead with the main finding", not "make it better"); apply and confirm; then one category of issue per turn. Small changes are easy to verify. [CCAR 14]
- Opening a turn with the current step and progress: the rule is owned by `.claude/skills/context-discipline/SKILL.md` section 6 (Fight drift); open it when a turn starts mid-workflow. [CCAR 14]
- Correcting a wrong turn one issue at a time: owned by the same section; open it when a correction is due. [CCAR 14]

Done when the next turn carries the goal, the active constraints and the prior output it needs. [CCAR 14]
