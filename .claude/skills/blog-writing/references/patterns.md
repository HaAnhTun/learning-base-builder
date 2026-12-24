# Patterns: article type, angle, blocks

Read the exact syntax of every block in `BLOG_REPO\docs\content-blocks.md` (the generated part) and the traps in `BLOG_REPO\docs\ai-article-authoring.md` before writing one; the sample packages in `BLOG_REPO\fixtures\article-packages\` show each composition. This file holds the judgment: which type, which angle, which block for which content.

## Article type (G0) and angle (G4)

Pick one purpose; the evidence decides, not habit. Most articles are not tutorials.

| Type | Choose it when the evidence is | Angle that works | Blocks that usually fit |
|---|---|---|---|
| Tutorial | a procedure that was really run, commands with observed output | the shortest path that works, then what breaks | `steps`, `code-tabs`, `file-tree`, `callout` (warning), `checklist` |
| Technical Deep Dive | code and config read in detail | how the mechanism works and where it surprises | `diagram`, `comparison`, `code-tabs`, `details` (appendix), `callout` |
| Experience Sharing | author statements about a problem met and a fix | the problem, what was tried, what worked, the lesson | `compare` (before-after), `timeline` (dated sources), `callout`, `takeaways` |
| Retrospective | decisions with outcomes on record | what was decided, what happened, what to change | `timeline`, `metrics` (only measured), `checklist`, `takeaways` |
| Opinion | a position the author stated | the thesis, the strongest objection, where it holds | `comparison`, `pullquote`, `details` (FAQ), `callout` |
| Case Study | context, constraint, decision, result with data | the constraint that forced the design | `metrics`, `compare`, `diagram`, `timeline` |

Angles with value: a technical problem and its fix; an architecture decision and its trade-off; a mistake and the lesson; a procedure that was really followed; a personal view of a technology. The angle must fit what the dossier can prove; an angle that needs experience the sources lack is `NEEDS_INPUT` or is replaced by one they support.

A large body of material becomes a series (the user asks, or the material holds more than about 2,500 words of separable questions): one question per part, 2 to 4 parts, each readable alone. Follow the series rules in `seo-and-package.md`.

## Content shape to block

Look for each shape in the material. A shape that is present and left as plain prose is a missed pattern; a block with nothing real to hold is padding.

| The material contains | Use | Needs real data? | Avoid when |
|---|---|---|---|
| a flow, an architecture, a state machine, a schema | `diagram` (Mermaid) | the nodes and edges come from the code | the picture would not match the code |
| a procedure with ordered actions | `steps` with `step` | commands you ran; commands copied from a README or a doc and not run go in a titled code fence ("theo README, chưa chạy") instead | the order does not matter |
| the same code in several languages or the same task per tool | `code-tabs` | each variant is correct | one language is enough |
| the same task for macOS, Linux, Windows | `tabs` | each platform's instructions | the text is essential (tabs hide it from find and print) |
| options judged on three or more criteria | `comparison` around a table | the cells are facts | there are fewer than three criteria |
| two or three alternatives, or exactly one before and one after | `compare` with `pane` | the contents are real | a plain paragraph says it |
| a warning, a constraint, a tip the reader must not miss | `callout` | none | more than three in one article, or each section has one |
| a command-by-command appendix, troubleshooting, an FAQ | `details` (same `group` = one-at-a-time) | none | the content is central |
| a directory layout | `file-tree` | the real tree | the layout is not the point |
| dated events | `timeline` with `event` | dates and facts from sources | the dates are invented to fill it |
| measured figures | `metrics` with `metric` | each figure has a ledger row | no measurement exists |
| things to verify, what the reader should do or check next, one sentence worth keeping | `checklist`, `takeaways`, `pullquote` | none | it repeats the text above it |
| an image the session produced | Markdown image with alt and caption, `figure` for wide or attributed | the file exists in the package | the image was not produced; use a `diagram` |
| several related images | `gallery` (2 to 12) | the files exist | one image tells it |
| a glossary | the `dl` HTML | none | fewer than three terms |
| code with a file name or highlighted lines | a fence with `title="..."` and `highlight="..."` | the code is real | |
| a sourced aside | a footnote `[^1]` | the source | |

Fence labels: the highlighted list is in `content-blocks.md`; anything else uses `text` plus a `title`.

## Richness

Lean toward a rich article whenever the material has the shapes above: a deep dive of 1,000 words or more usually holds four to six different block types, a short note one or two. The report lists every block used with the content it holds, and the reason each unused block was left out. Rules that keep richness honest:

- A block is planned in `outline.md` with the content it will hold. No content, no block.
- `metrics`, `timeline` and `event` are built only from ledger rows. A metric that the session did not measure is never written.
- A diagram follows the code it describes; re-read the code after drawing it. Its title, alt and caption are claims and need rows. No script checks Mermaid syntax and the page shows an unreadable diagram as source text, so keep to the types listed in `ai-article-authoring.md` and, when a Mermaid library is at hand (the blog's `frontend\node_modules`), parse the source.
- `figure`, `gallery` and Markdown images exist only for files the session produced (a real screenshot, a rendered diagram image). Everything else is a `diagram`.
- The essential text lives outside `tabs` and `code-tabs`.
- This is the difference from the authoring prompt's "a plain article is valid": plain is right when the material has no shape, not as a default.

## Compositions

Every composition closes as `voice.md` says (a `takeaways` block only for actions, not a recap).

- **Deep dive**: a lead paragraph naming the question; the problem with one `callout` for the constraint; the mechanism with a `diagram` and `code-tabs`; the trade-offs as a `comparison`; what to check as a `checklist`; closing `takeaways` or a single carried-away sentence.
- **Tutorial**: the outcome in the lead; prerequisites as a short list; `steps` with the commands; a `file-tree` of the result; `details` for troubleshooting; a `callout` where the procedure can lose data.
- **Experience / retrospective**: the situation; a `compare` before-after; a `timeline` when dated sources exist; the lesson in prose; `takeaways`.
- **Opinion**: the thesis; the argument in prose; a `comparison` for the strongest alternative; a `details` FAQ for the objections.

## Syntax traps that fail the import

A reminder only; `BLOG_REPO\docs\` wins (iron rule 8).

- A blank line before and after every block in the text; children of a block follow one another directly.
- The parent has more colons than its deepest child (`steps` 5, `step` 4, `callout` 3). `tabs`, `timeline`, `metrics` stay at the top level.
- `diagram` holds raw Mermaid, not a fenced block; quote flowchart labels that contain parentheses.
- No heading inside a block; a line of `---` or `===` right under text inside a block is a heading, so leave a blank line.
- A `comparison` holds a table; a `checklist` holds only tasks; `takeaways` holds a list; a `file-tree` folder ends with `/`.
- Body headings are `##` to `####`; there is no `#`, no contents list, no author block.
- `check.mjs` runs the repository's own validator (`validateBlocks`) over the body; run it after every structural edit.
