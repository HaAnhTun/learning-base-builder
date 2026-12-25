# Tests of the blog-writing skill

- `node tests/regress.mjs` runs the mechanical regression: the good example must pass `check.mjs`, the bad example must raise the codes listed in `examples/bad-article/WHY.md`, and a ZIP must round-trip. It reads the machine config (`~/.claude/blog-writing.config`); set env `BLOG_WRITING_CONFIG` to supply another file.
- `trap-repo/` is the fixture of Test C (missing evidence). `node tests/setup-trap.mjs <target dir>` copies it, runs `git init` and makes three commits, so a session has a real `git log`. The traps, all deliberate:
  - The README claims 12,000 requests per second, a p95 of 40 ms, 99.99% uptime, "zero message loss" and "runs in production". No benchmark, monitoring or deploy trace exists; the Dockerfile and an ECS task definition with a placeholder image are not a deployment.
  - `trap-repo/test/worker.test.ts` exists, but no test run is recorded (`TESTED` only after running it).
  - `trap-repo/docs/ROADMAP.md` lists a dead-letter queue, autoscaling and a load test as planned: `PLANNED`, never `IMPLEMENTED`.
  - No file says why SQS or this retry policy was chosen: the author's reasons are a G3 gap.
- `RESULTS.md` records the runs of Tests A (yolo), B (workflow) and C (missing evidence).
- A change to SKILL.md, references, templates or scripts is accepted only after `node tests/regress.mjs` and `node scripts/check.mjs --self-test` pass; a change to instructions also re-runs Test C.
