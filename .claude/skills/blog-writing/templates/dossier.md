# Dossier: <working title>

## Brief (G0)

| Field | Value |
|---|---|
| Topic | |
| Reader | who they are, what they already know |
| Purpose | one of Tutorial, Technical Deep Dive, Experience Sharing, Retrospective, Opinion, Case Study (+ optional secondary) |
| Depth | beginner, practitioner or expert; word target |
| Takeaway | the one thing the reader should leave with |
| Must stay out | named by the user, plus provenance exclusions |
| Language | vi, en or both |
| Series | no, or why and how many parts |
| Provenance | own, third-party or unknown, and the evidence for that |
| Mode | yolo or workflow |

## Sources (G1)

| # | Source | Opened how | Reliability (A to E) | Notes |
|---|---|---|---|---|
| S1 | conversation | read in full | D | |
| S2 | `path/to/file:line` | opened | B | |
| S3 | `git log --since ...` | run | A | |
| S4 | tests | located; run? yes/no | | |
| S5 | not found: deploy trace, benchmark | searched | | absence is data |

## Facts (G2)

Keep to the facts the article uses (about 40 rows or fewer). At a checkpoint show the brief, the gaps and a short summary of the facts, not the whole table. An outside fact (`kind: external`) carries `IMPLEMENTED` with a `doc:` source when an official page states it, `ASSUMED` when it is from memory.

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

## Gaps

| Gap | Impact on the article | Handling (omit, neutral wording, hedge, ask) | Question for the author |
|---|---|---|---|
