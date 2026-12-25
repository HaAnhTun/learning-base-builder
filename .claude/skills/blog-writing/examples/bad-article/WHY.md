# Why this article is rejected

Run `node scripts/check.mjs examples/bad-article --repo <BLOG_REPO>`. Expected finding codes, by gate (`tests/regress.mjs` asserts them):

- G0: `blocklist` is not triggered here (the terms are private).
- G2: `claim-path` (a source that does not exist), `claim-wording` (a PLANNED claim worded as done), `claim-evidence` (TESTED with no real evidence), `claim-orphan` (a quote that is not in the article), `claim-status` (IMPLEMENTED resting on "knowledge"), `provenance-label` (provenance `unknown` without a label).
- G3: `experience-source`, `experience-assumed` (an invented personal story), `experience-uncovered` ("Mình đã chọn Fargate ..." has no row).
- G5: `figure-uncovered` (p95, 40 ms, 10x, 410 ms), `external-unhedged` (a third-party fact from memory, stated as certain), `absolute` (a warning: an absolute with no ledger row).
- G7: `toi`, `banned-opener`, `banned-phrase` ("chúng ta sẽ cùng"), `series-nav`, `emoji`, `generic-heading`, `banned-closer`.
- G9: `ignored-key` (status), `unknown-key` (Date), `slug-generic`, `h1`, `toc`, `fence-label`, `alt-missing`, `image-missing`, `unsafe-html`, `title-length`, `excerpt-length`, `tags-count`.

What a rewrite does instead: states what the code shows (IMPLEMENTED with a real path), runs the benchmark or leaves the number out, writes the experience only when the author supplied it, and removes the cliché frame.
