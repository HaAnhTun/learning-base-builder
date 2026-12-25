# SEO and package

Everything here was read from the blog's code, not from general SEO advice. The authoritative contracts are `BLOG_REPO\docs\post-file-format.md` (keys, limits, importer behaviour) and `BLOG_REPO\docs\ai-article-authoring.md` (the authoring rules); read the front matter table and the package section there before writing a file, and defer to them if they differ from this page.

## What the writer controls

| Field | What it drives |
|---|---|
| `title` | `<title>` verbatim (no site suffix on articles), `og:title`, JSON-LD `headline`, the `<h1>`, the breadcrumb, RSS title |
| `slug` | canonical URL, `og:url`, sitemap, RSS link, hreflang targets |
| `excerpt` | meta description verbatim (no trimming, none if absent), `og:description`, JSON-LD `description`, the dek under the title, list cards, RSS, the first 300 characters in the newsletter |
| `category` | breadcrumb, JSON-LD `articleSection`, category page; **required to publish** |
| `tags` | JSON-LD `keywords`, tag pages |
| `cover`, `cover_alt` | `og:image`, the hero image (the only prioritised image), the list thumbnail; without a cover the site draws generated art |
| body headings, alt text, captions | table of contents (needs three or more `##` to `####` headings), anchors, accessibility |

The writer does not write meta tags, JSON-LD, hreflang or the sitemap; the page does.

## Writing each field

- **title**: one line, a specific promise, the keyword near the start only when it reads naturally. The page adds no suffix, so write the whole title. Aim for 65 characters or fewer (one line in a result); never "Phần 1" or "Part 1"; the limit is 255.
- **slug**: ASCII, lower case, hyphens, three to seven plain words from the title, about 60 characters or fewer (limit 255), distinctive (not `guide`, `notes`, `post`, `tutorial`). Always written in the front matter. Never changed after the first publish. It is unique across all languages, so an English sibling needs its own slug. Name the ZIP `<slug>.zip`.
- **excerpt**: 150 to 300 characters of finished prose that stands alone (the editor warns outside 100 to 400, the limit is 1,000). It is the meta description as written, so give the promise and the context in it. No Markdown, no "Bài viết này".
- **category / tags**: reuse the names that `api.mjs taxonomy` returns for the article's language (the importer matches case-insensitively, in the post language first). A name that does not exist is created as written, in its base language only. Cap: at most one new category and three new tags per article, all listed in the report. Three to five tags; no commas inside one; a tag name has up to 100 characters; a post has up to 20 tags (10 for an author account). Three to five tags in all, of which at most three may be new (with an empty taxonomy, three new tags are fine). A category is needed to publish; when none fits and no list can be read, leave it out and flag `NEEDS_REVIEW`.
- **language**: always written (`vi` or `en`); it must be enabled on the site.
- **headings**: `##` to `####`, no `#`, no contents list, no author or footer section.
- **links**: internal links are `/<lang>/posts/<slug>` with the language code of the target, pointing only at slugs that exist (the taxonomy result or the sibling parts of the same series). External links only to official pages you fetched; the site adds no `rel` or `target`. Link text says what it points to.
- **images**: alt text on every image, a caption where it helps; lower case ASCII names (`figure-1.png`), `assets/` folder, JPEG, PNG or WebP, 4 MiB each. Body images load lazily, so the cover is the only image that matters for the first paint.
- **cover**: render with `scripts/cover.mjs` from a 1280 by 672 canvas (output 2560 by 1344; the site shrinks the long edge to 2400). The hero crops to about 1.9:1 and the list thumbnail crops the sides to 3:2, so keep text and subject inside the middle (x from 100 to 1180). `cover_alt` describes what the image shows, 300 characters at most. When Chrome is missing, skip it and record the reason in `state.md` and the report.

## Series

Only when the user asks or the material is large. `series`, `series_part`, `series_description` all three or none; the same name and the same description in every part; parts numbered 1 to n, one package each, each readable alone. The body holds no part list and no "part 2 of 3" line (the page draws it). Link the parts with `/<lang>/posts/<slug>` where it helps the reader; the checker accepts a link to an unpublished part only through `--siblings` (`SKILL.md`, Phase 4). The series is applied only when an administrator imports it; for an author the three lines are ignored with a note.

## Package

```
<slug>.zip
  article.md          exactly one Markdown file
  assets/             optional: cover and body images, JPEG/PNG/WebP, lower case ASCII names
```

Nothing else in the ZIP (no README, no second `.md`, nothing outside `assets/`), no folder entries (they count toward the 40-entry limit), at most 4 MiB zipped, an article of at most 262,144 bytes. Every referenced image exists; every image is used or is the cover. `pack.mjs` builds it deterministically and re-reads it; `check.mjs` checks most of the same rules; only `pack.mjs` enforces the 40-entry limit, the zipped size, and the format and size of images other than the cover.

## Two languages

One package holds one article. `both` means two packages: different slugs, each with its own `language`, the same claim rows, copied into each package's own `claims.json` with the quotes rewritten, the second one written fresh in English. `translation_of` is never written (it is ignored). The user links the two posts afterwards in the editor's Translations panel; say so in the hand-off.

## The importer

- It reads one post per file. It never publishes, never features, never sets a date; a new post is a draft, and a post whose slug already exists is updated ("Will change"). A slug collision means: choose another slug.
- The backend does not read block syntax; the import page does, and it refuses to tick a file with a block problem. That is why `check.mjs` runs the repository's validator.
- `api.mjs preview <zip>` calls the read-only preview and prints per-file state (`new`, `will_change`, `unchanged`, `error`), notes and problems; fix every problem and read every note. It needs the backend (`API_BASE`) and an admin or author access token in `BLOG_ADMIN_TOKEN`; without them, record "preview skipped: <reason>" in the report.
- `api.mjs taxonomy --lang vi --out <folder>\taxonomy.json` reads the public lists of categories, tags, series and post slugs (only items with published posts). When the backend is unreachable, or reachable but listing nothing (a fresh install), it falls back to the stale snapshot `TAXONOMY_SNAPSHOT` and marks the file `stale`: reuse those names, flag category and tags `NEEDS_REVIEW`, and expect that a name may already exist. With no snapshot either, leave category and tags to the user and say so.
- Never apply. The user uploads the ZIP at `/admin/posts/import`, ticks it and imports, links translations, adds a missing category, publishes from the editor, and (for new categories and tags) adds translations under Admin > Topics.
- The default locale of a development stack (`vi`) can differ from production (`en`). Write the language code in every internal link regardless.
