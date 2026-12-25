# Dossier: <working title>

## Brief (G0)

| id | Field | Value |
|---|---|---|
| R1 | Topic | |
| R2 | Reader | who they are, what they already know |
| R3 | Purpose | one of Tutorial, Technical Deep Dive, Experience Sharing, Retrospective, Opinion, Case Study (+ optional secondary) |
| R4 | Depth | beginner, practitioner or expert; word target |
| R5 | Takeaway | the one thing the reader should leave with |
| R6 | Must stay out | named by the user, plus provenance exclusions |
| R7 | Language | vi, en or both |
| R8 | Series | no, or why and how many parts |
| - | Provenance | own, third-party or unknown, and the evidence for that |
| - | Mode | yolo or workflow |
| R9 | User instruction | one row per instruction the user gave (R9, R10, ...) |

## Sources (G1)

| # | Source | Opened how | Reliability (A to E) | Notes |
|---|---|---|---|---|
| S1 | conversation | read in full | D | |
| S2 | `path/to/file:line` | opened | B | |
| S3 | `git log --since ...` | run | A | |
| S4 | tests | located; run? yes/no | | |
| S5 | not found: deploy trace, benchmark | searched | | absence is data |

## Facts (G2)

Record every technical fact you may use, about 40 rows at most: keep the ones closest to the topic and note what you left out. At CP1 show the brief, the gaps and a summary of the facts; the full table is in `dossier.md`. An outside fact (`kind: external`) carries `IMPLEMENTED` with a `doc:` source when an official page states it, `ASSUMED` when it is from memory.

| id | Fact | Status | Source | Evidence | Used as |
|---|---|---|---|---|---|
| f1 | | IMPLEMENTED / TESTED / PLANNED / ASSUMED | `path:line` | command, outcome, date (TESTED) | fact / figure / external |

## Author experience (G3)

| Item | In code | Inferable | Only the author can confirm | Source or NEEDS_INPUT |
|---|---|---|---|---|
| The problem met | | | | |
| Why this solution | | | | |
| Approaches tried | | | | |
| Approaches that failed | | | | |
| The trade-off | | | | |
| The lesson | | | | |
| The author's opinion | | | | |

## For the review

The reviewer does not see the conversation. Fill this when a fact comes from the conversation or a run, at the latest with its `claims.json` row; a secret value becomes `<redacted>`.

| Claim or fact ids | The user's sentence, verbatim, with its turn; or the run: command, outcome, date |
|---|---|

| Image, log, trace or chart made in this session | Command (a chart block: the claim ids it plots) | Date |
|---|---|---|

## Gaps

| Gap | Impact on the article | Handling (omit, neutral wording, hedge, ask) | Question for the author |
|---|---|---|---|
