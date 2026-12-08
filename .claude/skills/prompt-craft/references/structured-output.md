# Structured output

## Choose the mechanism

| Need | Use |
|---|---|
| The whole reply is data (extraction, a classification label) | schema-constrained structured output on the response |
| Arguments of a tool call must be well formed | strict tool use on the tool definition |
| Tone, scope, style, loose format | instructions in the standing prompt, optionally one example |

- Both schema features rest on the same schema machinery and the same supported subset; use both when a workflow makes validated calls and then returns a structured summary.
- No schema feature available: name the fields and value types in words, show one or two examples of the exact shape, and validate in code with a retry path.
- Support depends on model and platform: check the current docs for the one in use (supported schema subset, limits).
- To force a format, use structured outputs, strict tool use, or an explicit format plus one example. Models from the 4.6 generation on reject a seeded partial assistant turn (prefill) with HTTP 400.

## What the guarantee covers

- Shape, not judgment. A vague field description still yields a wrong value inside a valid object.
- Two cases break it: a safety refusal and a max-tokens cutoff. Read the stop reason before parsing; on a cutoff, retry with a higher limit.
- Keywords outside the supported subset are not enforced during generation: the raw API rejects them, the SDK strips them into the description and validates afterwards. Treat them as suggestions, design them out (flatten recursion, inline references, keep patterns simple), and check those rules in code.
- Strict schemas share request-wide budgets (course figures: 20 strict tools, 24 optional parameters combined, 16 union-typed parameters, which include nullable types such as string or null); keep optional and nullable fields to those where absence is a valid result. The first call on a new schema is slower; structural or tool-set changes invalidate the cache, description edits do not.

## Schema design

- Mark a field required only when the data is present every time; a required field with no source data pressures the model into a plausible invented value.
- Make fields optional or nullable when absence is a valid result; that tells model and downstream code absence is expected. Choose null/omit when code branches on presence, a sentinel such as "unknown" when a uniform shape matters more.
- Use enums for any field that drives routing or classification.
- Write each description with: what the field means for this document type, the expected format (dates, identifiers, status codes), boundary cases (what counts and what does not), and priority when several candidates exist.
- Keep the schema flat where possible; nest objects or arrays of objects only as deep as the task needs, and define required versus optional separately for each nested object.
- Name fields for what they mean and put the format in the description.

Done when no field is vague, no required field can lack data, and every routing field is an enum.

## Test the schema

1. Missing field: input lacking a field yields null or omission, not an invented value.
2. Ambiguous input: two plausible matches resolve to the one the description prefers.
3. Type boundaries: very long strings, empty strings, zero, negative numbers.

Keep these as a small saved set per schema.

## Grounding

- Put the source text in the prompt and instruct extraction only from it; absence of evidence then gives an empty field instead of a fabricated one.
- Ask for the supporting passage per extracted field so unsupported values are visible. Label each source with an identifier in multi-document extraction.
- Combine grounding, citations and enum constraints; each addresses a different failure.

## Batch processing

Use the Message Batches API only for work nobody is waiting on (24-hour ceiling, about half the standard cost, no latency guarantee).

- Batch requests accept tool definitions, and the model can return a tool call, but a loop that needs your code to execute a tool and reply cannot run inside one batch (single turn, no round trip); split it into rounds or keep it synchronous.
- Server tools (web search, web fetch, code execution) run inside a batch request, because Anthropic executes them; only client-executed tools need the round trip.
- Give every request a `custom_id` and match results by it, never by position: results come back unordered and a positional read attaches data to the wrong record.
- Sample a small run first.
- Handle all four result states: succeeded, errored (validation error: fix the request; server error: retry), canceled, expired (resubmit).
