# Quality gates

Contents: Statuses, severity, hard and soft · The gates (G0 to G10) · Quality report.

Eleven gates: G0 to G4 are filled in Phases 1 and 2, the rest in Phases 4 and 5 (Phase 4 checks G2 to G4 again on the draft). `check.mjs` produces findings for the mechanical part of G0 (the blocklist scan), G2, G3, G5, G7, G8, G9 (marked **script**); every gate also has a judgment part that no script can do (who reviews it: `SKILL.md`, Phase 4). A gate is `PASS` only with an entry in the Evidence column: the script output line, or a file and line you opened.

## Statuses, severity, hard and soft

| Status | Meaning |
|---|---|
| `PASS` | The pass criteria hold, with evidence. A check that could not run is never `PASS`. |
| `FAIL` | A criterion is broken. Fix, remove the claim, or downgrade it. |
| `NEEDS_INPUT` | Only the author can answer. Ask (workflow) or record the question and continue with what is supported (yolo). |
| `NEEDS_REVIEW` | A judgment call you could not settle (a soft gate you could not fix, or a hand-off the user must look at). |
| `NOT_APPLICABLE` | The gate does not apply (say why), e.g. no code in an opinion piece for the code-example check. |

Severity: a `PASS` or `NOT_APPLICABLE` row carries `-`, or `Low` for an optional wording or polish remark. Any other row takes the first that fits: `Critical` (a hard gate `FAIL`, or a blocklist hit), `High` (a soft gate you could not fix), `Medium` (needs the author's answer or a review). Status is the state after the fix: `FAIL` means still broken; a fixed finding is `PASS` with the fix in Action.

- **Hard gates**: G2, G3, G5, and G10 when the next action is a publish. While one is `FAIL`, the article is not final, the first line of `quality-report.md` says so, and it is not packed; work on the other gates and sections continues. A hard gate in `NEEDS_INPUT` does not block `FINAL` when the text is already written without the unsupported claim: the first line says `FINAL`, and the next line lists the open questions.
- **Soft gates**: G0, G1, G4, G6, G7, G8, G9. A soft `FAIL` you cannot fix becomes `NEEDS_REVIEW`, never `PASS`; but while `check.mjs` still reports an error, or a preview that ran shows a state other than `new`, the article is `NOT FINAL` (`SKILL.md`, Phases 4 and 5).
- A blocklist hit (iron rule 4) is a `Critical` finding on G0 and blocks "final" like a hard gate.
- No overall score. Never trade a hard gate against a good score elsewhere.

Fix order: hard gates first; within a claim, correct or source first, then hedge, then remove. At most three fix rounds; a soft gate gets two.

## The gates

### G0 Intent Understanding (soft)
- **objective**: pin down what is written, for whom, and why.
- **inputs**: the arguments, the conversation, the project name and shape.
- **checks (script)**: the blocklist scan (a listed term, a missing or empty list). **Judgment**: topic; reader; purpose, exactly one of Tutorial, Technical Deep Dive, Experience Sharing, Retrospective, Opinion, Case Study (a second is allowed as secondary); depth; what the user wants the reader to take away; what must stay out (named by the user, plus the provenance exclusions); language and series wishes.
- **pass_criteria**: every field filled or defaulted with a note saying which.
- **failure_actions**: infer from the conversation and write the inference down; workflow asks at CP1.
- **output**: the Brief section of `dossier.md`.

### G1 Context Discovery (soft)
- **objective**: gather real evidence, ranked by how direct it is.
- **inputs**: conversation, source, README and docs, `git log` and `git diff`, tests and their results, config, architecture notes and decisions, logs and benchmarks. Order and reliability scale: `truth-and-evidence.md`.
- **checks**: each source was opened, not guessed from a file name; the git history of the relevant period was read; tests were located and it is noted whether they ran; a missing source is recorded as "not found" (absence is data).
- **pass_criteria**: the dossier lists each source with its reliability and the facts taken from it as `path:line`. A project path that is missing, or a project that is not a git repository, is recorded and makes G1 `NEEDS_REVIEW`.
- **failure_actions**: open the missing sources; if a source is unreachable, mark it and lower the reliability of what depends on it.
- **output**: the Sources and Facts tables of `dossier.md`.

### G2 Context Fidelity (HARD)
- **objective**: keep what is built, tested, planned and guessed apart.
- **inputs**: `claims.json`, `article.md`, the dossier.
- **checks (script)**: every row has a status of `IMPLEMENTED`, `TESTED`, `PLANNED` or `ASSUMED`; `quote` appears in the article; a source that looks like a path must exist; `TESTED` has `evidence` (command, outcome, date); `PLANNED` and `ASSUMED` quotes read as plans or guesses (hedge words). **Judgment**: the wording matches the status; no `PLANNED` reads as shipped; no `ASSUMED` reads as measured.
- **pass_criteria**: all of the above hold; each important claim has a source or says it is unverified.
- **failure_actions**: reword to the status the evidence supports, or delete the sentence, or earn the status by running the test now when that is safe and cheap.
- **output**: the Evidence and Issue columns for G2.

### G3 Author Experience and Information Gap (HARD)
- **objective**: no invented experience; the author's real reasons and trade-offs are in, and the gaps are visible.
- **inputs**: conversation (a reviewer has it only as quoted under `For the review` in `dossier.md`), the author's own commits, `KB_DIR` (read as `truth-and-evidence.md` bounds it), the dossier's author-experience map.
- **checks (script)**: every first-person experience sentence is covered by a ledger row; `experience` and `opinion` rows need a source of `conversation`, `user`, `git:`, `kb:` or `note:` and never have status `ASSUMED`. **Judgment**: split what is found in code, what is reasonably inferred, what only the author can confirm; list the problem met, why this solution, what was tried and failed, the trade-off, the lesson, the opinion.
- **pass_criteria**: no experience claim without a source; each gap is either filled from a source, written neutrally, or listed as `NEEDS_INPUT`.
- **failure_actions**: delete or rewrite to a neutral statement ("một cách làm hợp lý là ..."); workflow asks the author; yolo records the question in the report and ships the supported part.
- **output**: the Author-experience map and the `NEEDS_INPUT` list.

### G4 Article Angle and Outline (soft)
- **objective**: one angle with value, an outline that serves one thesis.
- **inputs**: brief, dossier, `patterns.md`.
- **checks**: the angle is not "tutorial by default" and fits the evidence (a problem and its fix, a decision and its trade-off, a mistake and its lesson, a procedure that was really followed, a personal view); the thesis fits in one sentence; the section order has a reason; the block plan names its content.
- **pass_criteria**: thesis, outline with evidence ids, block plan, and one line on why this structure.
- **failure_actions**: rebuild the outline from the thesis; drop sections without evidence.
- **output**: `outline.md`.

### G5 Technical Accuracy and Evidence (HARD)
- **objective**: nothing technical in the article is wrong or made up.
- **inputs**: the article, `dossier.md`, the code and config it describes, official documentation, `truth-and-evidence.md`.
- **checks (script)**: every figure (ms, %, MB, req/s, p95, versions, money) is covered by a ledger row. **Judgment**: API names and signatures, versions, config keys, the flow of control, database and infrastructure statements are checked against the source or the official doc (fetch it); each code example was run, or is labelled as not run; every image, log, trace and chart of numbers is listed under `For the review` in `dossier.md` as produced in this session, with its command or the claim ids it plots (iron rule 5); a third-party fact has `doc:<url>` evidence, or is hedged and listed under claims to confirm; terminology is used as the source uses it.
- **pass_criteria**: no unsourced figure, no unverified claim worded as certain.
- **failure_actions**: run the example, fetch the doc, correct it; otherwise hedge to the real level of certainty, or remove it.
- **output**: the Evidence and Issue columns for G5.

### G6 Content Value (soft)
- **objective**: the reader learns something beyond a description of what the author did.
- **checks**: what the reader can do or decide afterwards; why the solution was chosen; cause and effect explained; a concrete example; the trade-off; at least one insight that is not a paraphrase of the documentation; no padding.
- **pass_criteria**: you can state the takeaway in one sentence and point to where the article earns it.
- **failure_actions**: cut generic passages, add the missing reason or example from evidence.
- **output**: Evidence is the takeaway sentence and its location.

### G7 Author Voice (soft)
- **objective**: the owner's voice, not a corporate or an AI one.
- **checks (script)**: banned openers, closers, phrases and headings, emoji, `tôi` in a Vietnamese article, lecturing phrases. **Judgment**: direct, logical, opinionated; plain Vietnamese with the English terms developers really say; no staged emotion, no invented anecdote; the self-check of `voice.md`.
- **pass_criteria**: script clean and the self-check answered.
- **failure_actions**: rewrite the offending paragraph; the rewrite must not change a claim.
- **output**: the Evidence and Issue columns for G7.

### G8 Editorial Quality (soft)
- **objective**: it reads cleanly and consistently.
- **checks (script)**: heading structure, empty sections, duplicate headings, paragraph length, callout count. **Judgment**: logic between sections, consistent terms and tense, clarity, repetition, length suited to the subject (a short note stays short).
- **pass_criteria**: each section follows from the previous one; no repeated point.
- **failure_actions**: merge, cut or reorder.
- **output**: the Evidence and Issue columns for G8.

### G9 SEO and Publishing Readiness (soft)
- **objective**: the package imports without problems and the page metadata is sound.
- **inputs**: `seo-and-package.md`, the importer docs, `check.mjs` and `pack.mjs` output, the preview result.
- **checks (script)**: title, slug, excerpt, category and tags, heading hierarchy (no H1, `##` to `####`), internal link form `/<lang>/posts/<slug>` and target existence, image alt text and references, cover size and alt, block validation, package limits. **Judgment**: keywords appear where they belong and nowhere else; the title promises what the article delivers.
- **pass_criteria**: no script error, no `validator-missing`/`validator-failed` warning, preview `new`. With the block validator not built or the preview skipped, G9 is `NEEDS_REVIEW`.
- **failure_actions**: fix and re-run; an importer problem is always fixed, never ignored.
- **output**: the Evidence and Issue columns for G9.

### G10 Final Approval (hard when publishing)
- **objective**: the user sees the final text and what is still unverified before anything goes live.
- **checks**: the final article and the report are shown (path and summary); every `NEEDS_INPUT` and every `claims to confirm` is listed; the next action is named; `git -C BLOG_REPO status --short` shows no change outside `OUT_DIR` compared with the baseline in `dossier.md` (iron rule 6); for a series or `both`, once every package is written, `grep -h -E "^(slug|series)" <package folders>/article.md` shows the slugs listed in the first package's `outline.md` and, for a series, the same `series` and `series_description` in all parts and `series_part` covering 1..n; the report names each instruction found in a source, and none was carried out (iron rule 9); `grep -rnoiE "(token|password|secret|api.?key)\W{0,3}[:=]|bearer [a-z0-9]" <article folder>` lists lines to open, and no run file holds a secret value (iron rule 10).
- **pass_criteria**: the checks above hold and the hand-off is complete. This skill stops at the ZIP, so there is no publish to authorise; a request to apply or publish becomes `NEEDS_REVIEW` with the instruction to upload the ZIP at `/admin/posts/import` and publish from the editor.
- **failure_actions**: complete the hand-off sheet.
- **output**: the closing message and `quality-report.md`.

## Quality report

`quality-report.md` starts with one line: `FINAL` (no hard gate failing, no blocklist hit, no `check.mjs` error, and a preview that ran shows `new`) or `NOT FINAL: G<n> ...`. Then one row per finding, several rows per gate allowed:

| Gate | Status | Severity | Evidence | Issue | Action |
|---|---|---|---|---|---|
| G2 | PASS | - | check.mjs: 14 claims, 0 errors | - | - |
| G3 | NEEDS_INPUT | Medium | conversation | no reason given for choosing the queue | ask the author |
| G5 | PASS | - | README.md:41 | "p95 40 ms" had no measurement | removed the sentence, re-checked |

Below the table: unverified claims for the author to confirm, blocks used and why the rest were left out, taxonomy that the import will create, the preview result or why it was skipped, and ideas for follow-up articles. The full layout is `templates/report.md`.
