# Topology and fan-out

Open from SKILL.md section 2 when choosing how agents are wired, merging branch results, or running unattended.

## Pick the shape from the data flow

Read the task's data flow; the structure usually chooses itself.
1. Natural hierarchy (one agent decomposes, specialists execute): hub-and-spoke.
2. Order forced by data (each step needs the previous output): pipeline.
3. Loosely coupled agents, no shared state, no required order: peer-to-peer.
4. Need a complete decision log: use hub-and-spoke or pipeline.

Done when: the choice names the question that decided it.

## The three shapes

| Shape | Gains | Costs |
|---|---|---|
| Hub-and-spoke | One place for policy, state, audit, recovery | Hub is a single point of failure and a bottleneck; its context grows with every spoke |
| Pipeline | Modular stages, each swappable and testable | Latency is the sum of stages; a failed middle stage blocks the rest |
| Peer-to-peer | No single point of failure, lower latency | Hard to audit, emergent behaviour, no central state |

- The hub mediates all spoke communication. A Claude Code subagent returns its result to its parent, which fits hub-and-spoke.
- Handle errors at every pipeline boundary, not only at the end.

## Hybrids and anti-patterns

- Hybrids are legitimate (hub delegating into an internal pipeline). Name which subsystem each pattern serves, then define the handoff at every seam: output shape, failure behaviour, how state crosses.
- A hub needs a hierarchy to coordinate; with none, let the agents work directly.
- Do not choose peer-to-peer when a complete decision log is required: the log cannot be rebuilt afterwards, and instrumentation only partly compensates.

## Decomposition shapes

- Hierarchical: each level holds only its tier. Every added level lengthens the path an error travels back up. Add depth for real specialization.
- Sequential: order enforced by data dependency; easiest to debug; total time is the sum of steps.
- Parallel: independent branches, a fan-in at the end.
- Choose per segment from the dependencies.
- Over-decomposition: coordination costs more than the work. Under-decomposition: one failure restarts everything. False parallelism (dependent steps run together) fails quietly with wrong answers; run dependent steps in sequence.

## Fan-in

Fan-in collects successes, handles failures, restores order when order matters, and merges. Design each explicitly.

- Voting: branches answer the same question, majority wins.
- Concatenation: branches cover distinct segments, outputs are joined.
- Structured aggregation: each branch fills a named field of one object.
- Merge strategy shapes what each branch returns, so choose it first.
- Rate limits cap real concurrency; size batches to the limit.

Failed-branch policy (decided before dispatch): fail the whole run when every branch is required; proceed with partial results and flag what failed when partial is useful; retry only the failed branches. Return every failed branch in the merge with its error.

## Cost and fit

- Fan-out multiplies spend with the branch count; add orchestrator planning and result merging on top.
- Breadth-first work (many independent sources) fits fan-out. Tightly coupled work is sequential, one agent.

## Handoffs

- Use structured schemas with required fields, types and nullability at every boundary, so a mismatch fails loudly instead of defaulting to null.
- Design against an interface, so receivers are interchangeable.
- Confirm the receiver has what it needs before letting go of control.
- Every structured handoff payload carries a schema version field the receiver can inspect.
- A handoff is a stage boundary: log it per Validation gates in [error-handling.md](error-handling.md).

## Headless runs

A workflow that runs without a human (CI, scheduled job) takes one atomic task per invocation, a fully self-contained prompt, structured output, idempotent effects, scoped permissions and a timeout.
- Run every unattended invocation with `claude -p` (print mode), which runs the prompt non-interactively and exits.
- Pair it with `--output-format json`, capture stdout, fail the step on a non-zero exit, and set a step timeout.
- `--allowedTools` pre-approves the listed tools; it does not block others. To deny calls that would prompt, add `--permission-mode dontAsk` (read-only actions still run) and `permissions.deny` rules for anything that must never run.
