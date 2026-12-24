// Builds the importable package of one article folder and re-reads it.
//   node pack.mjs <article folder> [--out <zip path>] [--repo <project root>] [--deny term1,term2] [--siblings slugA,slugB]
// The folder holds article.md and an optional assets/ folder; the other files of the work folder (dossier, claims, report) are never packed.
// Runs check.mjs on the folder first (--repo, --deny, --siblings as there) and refuses on any error; no flag skips it.
// Writes <slug>.zip next to the article (slug from the front matter).
// Refuses (exit 1) what the importer refuses: more than one .md, files outside assets/, image formats, names, limits. Exit 0 with a summary otherwise.
import { existsSync, readFileSync, writeFileSync, statSync } from 'node:fs'
import { basename, join, resolve } from 'node:path'
import { check } from './check.mjs'
import { imageInfo, parseArticle, readZip, walkFiles, zipFiles } from './lib.mjs'

const LIMITS = { zip: 4 * 1024 * 1024, entries: 40, image: 4 * 1024 * 1024, article: 262144 }
const args = process.argv.slice(2)
const outIdx = args.indexOf('--out')
const val = (n) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : undefined }
const folder = args.find((a, i) => !a.startsWith('--') && !(i > 0 && ['--out', '--repo', '--deny', '--siblings'].includes(args[i - 1])))
if (!folder) { console.error('usage: node pack.mjs <article folder> [--out <zip>] [--repo <project root>] [--deny t1,t2] [--siblings a,b]'); process.exit(2) }
const dir = resolve(folder)
const problems = []
const article = join(dir, 'article.md')
if (!existsSync(article)) { console.error('article.md not found in ' + dir); process.exit(2) }

const articleBytes = readFileSync(article)
const parsed = parseArticle(articleBytes.toString('utf8'))
const slug = parsed.keys.slug
if (!slug || !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug)) problems.push('the front matter needs a slug of lower case ASCII letters, digits and single hyphens')
if (articleBytes.length > LIMITS.article) problems.push(`article.md is ${articleBytes.length} bytes (limit ${LIMITS.article})`)

const assets = walkFiles(join(dir, 'assets'), 'assets/')
const files = [{ name: 'article.md', data: articleBytes }]
const seen = new Set()
for (const a of assets) {
  const low = a.name.toLowerCase()
  if (/\.md$/i.test(a.name)) problems.push(`${a.name}: a Markdown file under assets/ makes the package refuse ("more than one Markdown file")`)
  if (!/^assets\/[a-z0-9._-]+$/.test(a.name)) problems.push(`${a.name}: use lower case ASCII letters, digits, "-", "_" and "." directly under assets/`)
  if (seen.has(low)) problems.push(`${a.name}: two names that differ only in letter case`)
  seen.add(low)
  const data = readFileSync(a.path)
  const info = imageInfo(data)
  if (!info) problems.push(`${a.name}: not a JPEG, PNG or WebP image`)
  if (data.length > LIMITS.image) problems.push(`${a.name}: ${data.length} bytes (limit ${LIMITS.image})`)
  files.push({ name: a.name, data })
}
if (files.length > LIMITS.entries) problems.push(`${files.length} entries (limit ${LIMITS.entries})`)

const zip = zipFiles(files)
if (zip.length > LIMITS.zip) problems.push(`the package is ${zip.length} bytes (limit ${LIMITS.zip}): shrink the images`)

// Re-read the archive exactly as a reader would.
try {
  const entries = readZip(zip)
  const md = entries.filter((e) => !e.isDir && /\.md$/i.test(e.name))
  if (md.length !== 1) problems.push(`the package holds ${md.length} Markdown files; exactly one is allowed`)
  for (const e of entries) {
    if (e.flags & 1) problems.push(`${e.name}: encrypted entry`)
    if (!e.isDir && e.name !== 'article.md' && !e.name.startsWith('assets/')) problems.push(`${e.name}: not the article and not under assets/`)
    if (!e.isDir && e.data().length !== e.size) problems.push(`${e.name}: size mismatch after reading back`)
  }
  if (entries.length !== files.length) problems.push('the entry count changed after reading the archive back')
} catch (e) {
  problems.push('the archive does not re-read: ' + e.message)
}

if (problems.length) {
  console.error('pack refused:\n- ' + problems.join('\n- '))
  process.exit(1)
}
const res = await check(dir, { repo: val('repo'), deny: val('deny')?.split(',').filter(Boolean), siblings: val('siblings')?.split(',') })
if (!res.ok) {
  console.error('pack refused, check.mjs reports errors:\n- ' + res.findings.filter((f) => f.level === 'error').map((f) => `${f.gate} ${f.code}${f.line ? ` line ${f.line}` : ''}: ${f.msg}`).join('\n- '))
  process.exit(1)
}
const out = resolve(outIdx >= 0 ? args[outIdx + 1] : join(dir, `${slug}.zip`))
writeFileSync(out, zip)
console.log(JSON.stringify({ zip: out.replace(/\\/g, '/'), bytes: statSync(out).size, entries: files.map((f) => f.name), slug, name: basename(out), reread: `ok: ${files.length} entries read back and matched` }, null, 2))
