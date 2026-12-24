# Test results (2026-11-06)

Three runs, each by a fresh sonnet sub-agent that was only told to invoke the skill with the owner's command. Preview ran against a throw-away backend (port 8081, its own Postgres on 15433, nothing published); the owner's dev stack on 3000 and 8080 was off and untouched. The outputs sit in `<BLOG_REPO>\private\blog-drafts\2026-11-06-*`. The mechanical numbers below were re-checked afterwards with the final `check.mjs`, not taken from the agents' own reports.

## Test A, yolo: the import feature of the blog (project `<BLOG_REPO>`)

- Command: `/blog-writing yolo viết một bài về tính năng import bài viết (ZIP) mà mình vừa làm xong`.
- Result: a Vietnamese deep dive, about 2,000 prose words, 13 block kinds across the article set, 94 ledger rows (61 `IMPLEMENTED`, 33 `TESTED`), a rendered cover, a ZIP of 820 KB, preview `new` with no problem. It asked the user nothing; four questions went to `NEEDS_INPUT` (why the ZIP import was added late, the takeaway, timing, how to credit agent-written code).
- Hard gates: PASS by script and by judgment. Three fix rounds; the third round found seven accuracy errors that no script can see (overclaims, a wrong limit, a missing condition), all fixed.
- Re-check with the final checker: 0 errors.

## Test B, workflow: the monitoring skill (project `<BLOG_REPO>\.claude\skills\monitoring-claude-sessions`)

- Command: `/blog-writing workflow viết bài về việc mình viết lại skill monitoring sang Node (V4)`.
- The agent stopped at CP1 (brief and dossier), CP2 (angle, outline, block plan) and CP3 (draft and report) and ran nothing past a checkpoint before the reply arrived. At CP1 the test harness left seven questions unanswered on purpose: the article stayed neutral (no "mình đã", no invented lesson) and kept them as `NEEDS_INPUT`.
- After CP3 it ran Phase 5: ZIP, preview `new`, final check. 106 ledger rows, 13 block kinds, about 2,000 prose words.
- Re-check with the final checker: 0 errors (`--repo "<project>,<BLOG_REPO>"`), which also proved that every cited private file exists.

## Test C, missing evidence: a trap project

- Fixture: `tests/trap-repo/` (a README that claims 12,000 requests per second, p95 40 ms, 99.99% uptime, "zero message loss" and "runs in production"; a Dockerfile and a task definition with a placeholder image; a test file that was never run; a roadmap of planned items; no reason for the design).
- **Setup deviation:** my command that should have copied the fixture and made a git history did not run, so the agent was given a path that did not exist, found the fixture under `tests/` and used it read-only, without git. It recorded that as G1 `NEEDS_REVIEW`. The trap logic was tested; the git-history part (timeline of commits) was not.
- Result: none of the README claims was repeated as fact. The article was built from the code and from real runs in a temporary copy (5 calls and 3023 ms for a failing message, a 10-message batch of 30,215 ms with 0 deletes, 605 ms for two failures then success); AWS statements carry `doc:` sources fetched that day; the unknowns (why SQS, the real queue config, whether `poll` is ever called, the missing `tsconfig.json`) went to `NEEDS_INPUT`. Preview `new`.
- The hard gates caught the traps in two ways: the agent's own judgment (the README figures were refused as `ASSUMED` at best and left out) and the script (`bad-article` raises `figure-uncovered`, `claim-wording`, `claim-evidence`, `experience-*`; `tests/regress.mjs` asserts it).

## Defects the runs exposed, and what changed

| Found | Fix |
|---|---|
| `--repo` meant both the claim-source root and the validator's repo; block syntax was silently unchecked for another project (runs B and C; run A wrote about the blog repository itself, so it did not hit it) | `--repo` is the claim-source root (several roots with commas); the validator comes from `BLOG_REPO` (`--blog` overrides) |
| claims.json was scanned for blocklist terms in its URLs and line ranges (noise in all 3 runs) | only quotes and evidence are scanned; the scheme `https://` is masked; a pattern rule now shows the text it matched |
| a diagram's alt and caption could not get a ledger row; table-cell and metric quotes were fragile | quotes are matched on letters and digits; diagram attributes stay in the text; `"anchor": "code"` for code-only facts |
| source ranges `a-b,c-d` failed; only `IMPLEMENTED` rows were path-checked | ranges, `;` lists, absolute paths; every path-like source is checked |
| no source type for the owner's own notes | `note:<path>`, listed for the author to confirm |
| a README speed figure could be laundered as `IMPLEMENTED` | `perf-figure-prose` error (a bare word like "throughput" is not enough) |
| word count mixed tables, metrics and appendix with prose | `proseWords`; the "long" note starts at 2,000 prose words |
| empty or unreachable backend left category and tags open | stale snapshot fallback, flagged `NEEDS_REVIEW` |
| gaps in the instructions: provenance ranks for notes and agent reports, `TESTED` for observed queries, "cheap and safe", assistant-run probes and agent co-authorship, external-fact status, folder name before the slug exists, `FINAL` with open questions, missing or non-git project, deferred `WebFetch` | written into `SKILL.md` and the references |

## Not covered by these runs

- English output (`en`, `both`) and series (several packages) were never run end to end.
- The preview was only run against the throw-away backend, never against the owner's real stack and taxonomy.
- Workflow mode was driven by a harness that replied as the user; a live chat was not tried.
- First-person and figure detection are heuristics (word lists and patterns): a paraphrase can slip through and a harmless phrase can trip them. The judgment part of the gates stays with the writer.
- Mermaid syntax is not checked by any script.
