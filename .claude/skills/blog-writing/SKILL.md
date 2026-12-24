---
name: blog-writing
description: Write a blog article from real work (this session's conversation, a repo, git history, tests) as an importable ZIP draft for the owner's bilingual blog, every claim traced to evidence. Use when the user asks for a blog post, bài viết or write-up about what was built or learned, says "dùng blog writing skill" or "viết blog theo YOLO/Workflow mode", or runs /blog-writing.
argument-hint: "[yolo|workflow] [topic or instructions]"
---

# Blog writing

Turns work that really happened into one article (or one series) packaged for the blog's importer. Evidence first, voice second, nothing invented.
Speak to the user in Vietnamese. The article language follows `LANGUAGE`.

Arguments: `$ARGUMENTS`

## Config

Edit a value here to change the behaviour for every session.

```
DEFAULT_MODE = yolo
LANGUAGE     = vi            # en only when asked; "both" = two packages with different slugs
SKILL_DIR    = C:\Users\Administrator\.claude\skills\blog-writing
OUT_DIR      = D:\mvp\private\blog-drafts       # one folder per article: <yyyy-mm-dd>-<slug>\
BLOG_REPO    = D:\mvp                           # docs\ and frontend\ (the block validator is built from it)
BLOCKLISTS   = D:\mvp\private\blocklist\personal-data.txt ; D:\mvp\private\blog-content\tools\leak-terms.txt
KB_DIR       = D:\mvp\private\knowledge-base\technical-knowledge-base
TAXONOMY_SNAPSHOT = D:\mvp\private\blog-content\tools\known-taxonomy.json   # stale names of the real site; used only when the backend is down or lists nothing
VOICE_SAMPLES= D:\mvp\private\post-rewrite\*.new.md ; D:\mvp\private\voice-minh\b\*.md
API_BASE     = http://localhost:8080            # env BLOG_API_BASE overrides; admin token in env BLOG_ADMIN_TOKEN
```

## Mode

The first word of the arguments is the mode: `yolo` or `workflow` (so are "viết blog theo YOLO mode", "dùng Workflow mode"). Anything else means `DEFAULT_MODE`, and the rest is the topic. The user may switch mode at any time ("chuyển sang workflow"); a switch takes effect at the next phase boundary. A mode changes how often you stop, never which hard gates apply.

- **yolo**: run the phases back to back and ask nothing. A missing fact becomes `NEEDS_INPUT`: write what the evidence supports, leave the rest out or hedge it, and put the question in the report.
- **workflow**: stop at three checkpoints and wait for the user.
  - CP1 after Phase 1: show the brief and the dossier; the user adjusts the goal.
  - CP2 after Phase 2: show the angle and the outline; the user approves them.
  - CP3 after Phase 4: show the reviewed draft and the report; the user approves or asks for changes.
  A checkpoint the user waives ("bỏ qua checkpoint 2") is skipped; the hard gates stay.

## Phases

Work in `OUT_DIR\<date>-<slug>\` and keep every step's output as a file there: the date is today's local date (`date +%F`), the slug in Phase 1 is provisional and Phase 2 sets the final one and renames the folder. A phase is done when its completion criterion holds, not when its text is written.

If the project path is missing or is not a git repository, say so in the dossier and mark G1 `NEEDS_REVIEW`. `WebFetch` and `WebSearch` can be deferred tools: load them with `ToolSearch` before reading an official page.

1. **Discovery** (G0 to G3). Read `references/truth-and-evidence.md` first. Fill `templates/dossier.md` into `dossier.md`: the brief, the sources with their reliability, every technical fact with a status and a source, the author-experience map, the gaps.
   Done when: every fact carries `IMPLEMENTED`, `TESTED`, `PLANNED` or `ASSUMED` plus a source; every gap has a handling; the provenance is classified `own`, `third-party` or `unknown`.
2. **Planning** (G4). Read `references/patterns.md` and `references/seo-and-package.md`. Fill `templates/outline.md` into `outline.md`: one angle, one thesis sentence, the outline, the block plan, the draft title, slug and excerpt, the series and language decisions.
   Run `node SKILL_DIR\scripts\api.mjs taxonomy --out <article folder>\taxonomy.json` first; the checker reads that file. It lists the live site; when the backend is down or lists nothing it falls back to the stale snapshot (`TAXONOMY_SNAPSHOT`): reuse those names and mark category and tags `NEEDS_REVIEW`. With neither, it prints `skipped: ...` and category and tags stay for the user. Three to five tags in all, at most one new category and three new tags.
   Done when: each section names the evidence rows it rests on, and each planned block names the content it holds.
3. **Drafting**. Read `references/voice.md`. Write `article.md` and, in step with it, `claims.json` (schema in the truth reference), then the assets (`scripts/cover.mjs` for a cover).
   Done when: every sentence that states a fact, a figure or the author's experience has a row in `claims.json`.
4. **Review** (G2 to G9). Run `node SKILL_DIR\scripts\check.mjs <article folder> --repo <project root>`, judge the gates it cannot, fix, run again. `--repo` is the root of the claim sources (commas for several roots, such as the project and the folder of its private notes); the block validator always comes from `BLOG_REPO`. Add `--deny "name1,name2"` only for a third-party or unknown project (its own names); for an own project it just makes noise. Read `references/quality-gates.md` for the gates and the report format. Fill `templates/report.md` into `quality-report.md`.
   Done when: no hard gate is `FAIL`, or each `FAIL` is listed first in the report with its removed or hedged claim; at most three fix rounds.
5. **Finalization** (G9, G10). `node SKILL_DIR\scripts\pack.mjs <article folder>` writes `<slug>.zip` and re-reads it. When the backend answers, `node SKILL_DIR\scripts\api.mjs preview <zip>` runs the importer's read-only preview and `api.mjs taxonomy` supplies the real slugs, categories and tags. Fix what the preview reports.
   Done when: the ZIP re-reads clean, the preview shows state `new` (or is recorded as skipped with the reason), and the report lists what stays unverified.

Close with a Vietnamese report: the folder, the ZIP path, the gate table in one screen, the `NEEDS_INPUT` questions, and the next step for the user (upload `<slug>.zip` at `/admin/posts/import`).

## Iron rules

1. **Ledger.** Every factual sentence, figure and first-person experience has a row in `claims.json` with a status and a source. A sentence without a row is deleted or hedged.
2. **Status stays honest.** A Dockerfile is `IMPLEMENTED` at most; a test file is not a passing test; a benchmark in a README is not a measurement. `TESTED` needs a run observed in this session or a dated result on disk.
3. **Experience has an owner.** The author's story comes from the conversation, the author's own git history or the KB. No source: write it neutrally, or `NEEDS_INPUT`.
4. **Provenance.** Own project: first person allowed where the ledger supports it. Third-party or unknown project: write a generalised pattern or explainer, label examples "ví dụ minh hoạ", name no repo, company or customer, keep no business figure. The blocklist scan runs every time.
5. **No invented artifact.** No screenshot, log, trace or chart of numbers that the session did not produce.
6. **Stop at the ZIP.** Never apply an import, publish, commit, push or edit the blog repository. Preview is read-only.
7. **Hard gates first.** G2, G3, G5 (and G10 when publishing) decide whether the article is final. A single score never overrides them.
8. **One source of syntax.** Block syntax, limits and front matter keys are read from `BLOG_REPO\docs\` at run time, so this skill never carries a copy that can drift.

## References

- Before gathering facts or classifying a claim, or whenever a source or the author is in doubt: `references/truth-and-evidence.md`.
- Before choosing the angle, the structure or the blocks: `references/patterns.md`.
- Before writing the title, slug, excerpt, front matter, images or the package, or deciding series and language: `references/seo-and-package.md`. It names the repo docs to read for syntax.
- Before drafting prose: `references/voice.md`.
- At review and when the report is written: `references/quality-gates.md`.
- Shape of an accepted draft and of a rejected one: `examples/good-article/`, `examples/bad-article/`.
