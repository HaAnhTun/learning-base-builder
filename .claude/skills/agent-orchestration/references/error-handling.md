# Error handling

Open from SKILL.md section 5 when designing recovery, writing a subagent's error path, or when a tool returned nothing.

## Classify first

Ask where the failure originated.

| Class | Meaning | Recovery |
|---|---|---|
| Tool | The tool or API reported it (timeout, rate limit, bad input, denied) | Transient: retry with backoff. Permanent: fallback or escalate |
| Reasoning | The tool ran; the plan or reading was wrong | Change the prompt or context, or escalate; an identical retry repeats the result |
| Environment | The tool could not reach its own dependency (network, database, filesystem) | Wait, retry after a delay, monitor |

## Caps

State each cap once, here. Defaults apply unless the task states another number and a reason.
- Retry cap: 3 attempts per step, the first call counting as attempt 1; retries use exponential backoff with jitter and honour a retry-after hint; the third consecutive failure stops retrying and escalates with a log of attempts.
- Replan cap: 2 replanning cycles per goal.
- Evaluator loop cap: 3 iterations, then report the last score.
- At any cap, stop and escalate (the evaluator loop instead reports its last score); each cap exists so loops end in a decision.

## Retry and abort

- Abort permanent errors at once (invalid input, permission denied, auth failure, wrong plan) and surface them visibly.
- Ambiguous error (a 500 could be either): one retry after a delay, then treat as permanent.
- Retry cap reached: abort and escalate upstream.

## Where to catch it

The propagation boundary is a design choice; write it down.
- Recover locally and log it: retryable transients, recoverable validation failures, idempotent refetches. Test: the orchestrator's plan would not change.
- Propagate: scope violations, policy denials, retry caps reached, anything that changes sequencing or allocation.
- Unsure: propagate with low severity, since a warning can be dismissed and an unreported failure cannot be acted on.
- Log every local recovery (type, time, retries needed). A subagent retrying on nearly every call signals a degraded dependency.
- Aim between the extremes: report what changes the plan, absorb the rest.

## Error envelope

Failures cross the boundary as a typed object:
- `error_type`: machine-readable category to branch on.
- `severity`: warning (log, continue), recoverable (retry with backoff or fallback), fatal (halt the dependent chain, escalate). Decide the policy per severity in advance.
- `context`: subagent id, task reference, enough input state to reconstruct.
- `completed_steps`: how far it got, so a retry resumes there and side effects happen once.
- `recovery_hint`: optional suggestion; the orchestrator may ignore it.

Retried writes carry an idempotency key, so a repeat returns the earlier result. Add a span id per hop when nesting is deep.

## Empty result vs access failure

An empty tool result is ambiguous: either the source was checked and nothing matched, or the tool never reached it. The model reads both as "nothing exists".
- Put a mandatory status enum on every tool response: success, empty, partial, access_failure. Name each branch in the prompt, since an unnamed branch gets the model's own assumption. A subagent handback adds `needs_decision` (defined in SKILL.md section 6).
- Map in the wrapper: HTTP success with empty body is `empty`; 4xx, 5xx or a timeout is `access_failure`; a truncated body is `partial`.
- Retry only `access_failure`.
- Words follow status: "found nothing" for confirmed empty; "couldn't check" for access failure; "may be incomplete" for partial.
- Log each access failure when it happens: time, tool and endpoint, error class, retry applied and outcome.

## Fallback chains

- Order alternatives in advance (primary, alternate tool, cached result, escalate). Each step fires when the previous one failed, and the chain ends in an explicit result or escalation.
- Test each fallback under the conditions that break the primary.
- Degraded output carries a flag or confidence field that propagates to every downstream consumer.
- Partial result or full failure: if partial output is low-risk and reversible, pass it on, flagged; if high-risk and irreversible, escalate first.

## Validation gates

Put a gate at each stage boundary, before the output feeds the next step.
- Plausibility means these checks: schema matches, values in range, result non-empty, key entities present, no contradiction with the input.
- Run a check before acting (inputs, permissions) and after (outputs, business rules, anomalies). Runtime limits (cost, iteration cap, scope) catch slow drift.
- Match the response to the risk: hard block for non-negotiable limits, soft warning for advisory concerns, escalation for ambiguous cases.
- Gate failure order: retry with corrected input, then fallback, then human or alert.
- Log inputs and outputs at every boundary, not only on error, in a structured format, so a silent failure leaves a trace. For a handoff, record sender, receiver, timestamp, a summary of what was passed, the verification result and any error, so a failure that surfaces downstream is traced from the log.
