# Truth and evidence

How a fact gets into the article: found directly, classed honestly, written at exactly the certainty it earns. Covers G1, G2, G3, G5 and the provenance rule.

Contents: Where to look (G1) · Status vocabulary (G2) · claims.json · Author experience and gaps (G3) · Provenance · Defects seen in earlier runs.

## Where to look (G1), in order of directness

| Rank | Evidence | Reliability |
|---|---|---|
| A | Output you observed: a command you ran in this session, or a result the user pasted with its date | highest |
| B | Code or config you opened (`path:line`) | high for "what the code does", none for "what runs in production" |
| C | Official documentation you fetched (`doc:<url>`), the repo's own docs | high for the documented version |
| D | A statement in the conversation, a note or spec the owner wrote (a decision record, a brief), a report written by an earlier agent session that you have not re-checked | what was said or recorded, not what is true; an agent's report is only a lead to the code |
| E | Memory or general knowledge, including yours | unverified: hedge it and list it |

When two sources disagree, record both in the dossier with their rank. For what the code does, the opened code or an observed run wins; for intent or experience, ask the author (`NEEDS_INPUT` in yolo and leave the point out). List each conflict and how it was settled in the report.

Read, do not infer, and bound each read: the whole conversation (summaries included); `git log --stat` for the period of the work written about (default: the last 30 commits), with authors, then `git diff` only for the paths the article uses; the tests and where a result is recorded; README, docs, ADRs, changelog, and logs and benchmark files with their dates (search them for the topic and read the matching sections); config such as Dockerfile, compose, IaC (existence only). Write "not found" for a source that does not exist; absence is information (no deploy trace, no benchmark file, no test run).

Notes in the user's memory folder describe preferences, not project facts: a fact taken from them is rank E until re-checked in the repo. A private spec or decision record that you opened is rank D for "what the owner decided" and rank B for "what the file says"; a note written by an agent is rank E until its claim is confirmed in code or by a run.

## Status vocabulary (G2)

Applies to claims about the project or system. A claim about the outside world is `kind: external` (see below).

| Status | Means | Looks like it but is not |
|---|---|---|
| `IMPLEMENTED` | The behaviour exists in source or config you opened (`path:line`) | a file's name or a README sentence |
| `TESTED` | A command you ran (or a dated result on disk) observed the claimed fact itself: a test run, a measurement, a probe, or a query such as a commit count or a file size. `evidence` holds the command, the outcome and the date | test code that exists; a CI badge; a pasted "it passed" with no date |
| `PLANNED` | A plan, roadmap line, TODO, issue or intention | a half-written module |
| `ASSUMED` | Inferred or remembered, with no checked source | "it must work like this" |

For `experience` and `opinion` rows the status says how you know the author said or did it: `IMPLEMENTED` when a source (`conversation`, `user`, `git:`, `kb:`, `note:`) records it; never `ASSUMED`.

Pairs that stay apart: a Dockerfile is `IMPLEMENTED` at most, never "runs in production"; ECS or Terraform config is not a deployment; a test file is not a passing test; a benchmark described in a doc is not a measurement; a feature flag existing is not the feature enabled. When a check is cheap and safe (it ends within a couple of minutes and writes nothing outside a temporary copy), run it and earn `TESTED`. When the project may not be written to or the run is long (a nine-minute suite), do not skip it silently: run it in a temporary copy, or cite the dated result on disk with its commit, and say in the article which of the two it is.

The wording follows the status. `IMPLEMENTED`: "the code does X". `TESTED`: "I ran X and saw Y" (with the figure from the run). `PLANNED`: "the plan is X", "dự kiến X". `ASSUMED`: "X is probably so; I have not checked", "mình đoán X, chưa kiểm".

## claims.json

One file next to `article.md`. The checker reads it; so does the report.

```json
{
  "provenance": "own",
  "claims": [
    { "id": "c1", "quote": "the importer never publishes a post", "kind": "fact",
      "status": "IMPLEMENTED", "source": "src/import/publish.ts:42", "evidence": "" },
    { "id": "c2", "quote": "the suite ran green: 128 tests passed", "kind": "fact",
      "status": "TESTED", "source": "conversation", "evidence": "npm test -> 128 passed, 2026-11-06" },
    { "id": "c3", "quote": "mình chọn queue vì cần retry", "kind": "experience",
      "status": "IMPLEMENTED", "source": "conversation", "evidence": "user said it in turn 3" },
    { "id": "c4", "quote": "Playwright 1.49 can emit a trace on first retry", "kind": "external",
      "status": "IMPLEMENTED", "source": "doc:https://playwright.dev/docs/trace-viewer", "evidence": "fetched 2026-11-06" }
  ]
}
```

- `quote`: a snippet of `article.md` (at least 12 characters; the script rejects fewer than 10 letters and digits), the anchor between the sentence and its row. It is compared on letters and digits only, so bold, backticks, table pipes and list markers do not matter: quote a table row as its cells in order. The title, the excerpt, block attributes (a `metric` value, a `diagram` alt and caption) and the prose count; a fact that lives only inside a code fence gets `"anchor": "code"` and its quote must then occur in a fence.
- `kind`: `fact` (about the project), `figure` (a number the article states), `experience` (what the author did, met or learned), `opinion` (what the author thinks), `external` (about a third-party tool or the world).
- `source`: `path[:lines]` (relative to a `--repo` root, or absolute; ranges `12-20,30-35`; several sources joined by `;`), `git:<sha>`, `conversation`, `user`, `kb:<file>`, `note:<path>` (a record the author wrote; the report lists it for the author to confirm), `doc:<url>`, or `knowledge` (rank E). A source that looks like a path must exist, whatever the status.
- `evidence`: required for `TESTED`: the command, the outcome, the date. Optional otherwise.
- Top-level `provenance`: `own`, `third-party` or `unknown`.

A README, a changelog or any prose file is not a measurement: an `IMPLEMENTED` row that quotes a speed, load or uptime figure and cites such a file is an error (`perf-figure-prose`). Run it and use `TESTED`, or drop the figure.

What needs a row: every sentence that states a fact, a figure or the author's experience or opinion. Plain explanation of a concept does not, but a concept stated as true of this project does. A number in a `metric` block, a table cell, or a figure caption is a figure.

`external` claims: the status is `IMPLEMENTED` when an official page you opened states it (`doc:<url>` plus the fetch date in `evidence`, and the version it describes) and `ASSUMED` when it comes from memory. `doc:` earns a clean pass. `knowledge` is allowed only with hedged wording ("theo tài liệu mình nhớ", "cần kiểm lại với phiên bản đang dùng"), and the claim goes into "claims to confirm" in the report.

## Author experience and gaps (G3)

Split everything the article would say about the author into three groups and write each differently:

1. **Found in evidence.** A commit the author made, a decision recorded in the conversation, a note in the KB with a source rank. First person is allowed.
2. **Reasonably inferred.** Why a choice is sensible given the code. Write it as reasoning, impersonal: "một lý do hợp lý là ...", not "mình đã nghĩ rằng ...".
3. **Only the author can confirm.** The reason for the choice, the approaches that failed, the opinion, the lesson. Without a source this is `NEEDS_INPUT`: leave the sentence out, write the neutral version of the same point, put the question in the report ("Vì sao chọn X thay vì Y?").

The KB at `KB_DIR` holds the author's background with an evidence scale (remembered, user-stated, incomplete, unknown). Search `KB_DIR` for the topic terms and read only the matching sections. Use it only for what it states with a source; treat "incomplete" and "unknown" items as hypotheses. Whose commits count as the author's: those of `git config user.name`; other contributors' work is described in third person.

Opinions are experience too: "mình nghĩ", "theo mình", "mình ưu tiên" need a row with a source of `conversation`, `user`, `git:`, `kb:` or `note:`. A conclusion the author never stated is written as an argument ("điều đáng cân nhắc là ..."), and the author's own verdict goes to `NEEDS_INPUT`.

Never produce: a story of a bad night, a failure, a team, a deadline, a feeling or a before-and-after that no source gives. Analogies are fine when they explain a mechanism; they are never presented as what happened.

Runs and probes the assistant made during the session are facts about the project (`TESTED`, with the command), not the author's experience. Describe them impersonally ("chạy thử trên một bản sao cho thấy ..."), or in first person only when the user did the run or said it. When the git history carries a `Co-Authored-By` trailer from an agent or the owner's notes say agents wrote the code, do not write "mình tự viết": describe the code in the third person and put "how to credit the agents" into `NEEDS_INPUT`.

## Provenance (the masking rule)

Classify the project in the dossier:

- `own`: the owner's personal project (the blog, personal tools and skills), shown by the path, the remote, the project's own docs or a statement of the user.
- `third-party`: an employer's or a client's work, or open source the owner does not run.
- `unknown`: anything not clearly `own`. Treat it as `third-party`.

For `third-party` and `unknown`: write a generalised article (a pattern, an explainer with an example labelled "ví dụ minh hoạ", a checklist, or a design walkthrough of a fictional system labelled "không phải hệ thống thật"). Strip the repository, company, customer and product names, internal tool and error-code names, hosts, paths, ids, business figures and scale, and the details that give the domain away (field names, document types, languages and character sets of the data). Public technology names stay (SQS, Playwright, PostgreSQL). Record `NEEDS_INPUT` on provenance so the author can overrule. For these two cases pass the project's own names to the scanner: `check.mjs --deny "name1,name2"`. Do not pass `--deny` for an `own` project: it scans the folder name too and only makes noise.

The scanner always reads `BLOCKLISTS`. A missing blocklist file is a G0 error (`blocklist-missing`).

## Defects seen in earlier runs, and the rule that catches each

| Seen | Rule |
|---|---|
| "tôi học tầng hai trước", "cách làm của tôi" with no source | experience needs a source (G3 script) |
| a hedged note written as an event ("đã cân nhắc Fargate 4 vCPU") | status wording (G2) |
| "tôi đã khôi phục thử" from a checklist line | experience needs a source; a checklist line is `PLANNED` |
| domain details that identify the client (a field set, a language) | provenance masking |
| a claim about data or design that no source states | every fact has a row |
| an example that contradicts its own table or caption | G5 judgment: re-read each example against the text around it |
| an unmeasured superlative or an absolute ("luôn", "chắc chắn") | hedge or measure (G5, G7) |
| a typo example whose edit distance disagrees with the sentence | run the example (G5) |
| third-party facts stated from memory | `external` rows with `doc:` or hedge (G5) |
| a dry, lecturing tone | `voice.md` |
