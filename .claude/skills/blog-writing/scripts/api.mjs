// Talks to the blog backend, read-only. Never calls the import APPLY endpoint.
//   node api.mjs status                                   is the backend reachable?
//   node api.mjs taxonomy [--lang vi] [--out file.json]   public lists: categories, tags, series, every published post slug
//   node api.mjs preview <file.zip|file.md>... [--json]   the importer's read-only preview (needs an admin or author token in env BLOG_ADMIN_TOKEN)
// Backend: --api <url>, else env BLOG_API_BASE, else API_BASE of SKILL.md. Exit codes: 0 ok, 1 a file is in state "error", 2 the request failed,
// 3 skipped (backend unreachable or no token): say "skipped: <reason>" in the quality report, never "passed".
import { existsSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { basename } from 'node:path'
import { loadConfig, slugify } from './lib.mjs'

class Exit extends Error { constructor(code) { super('exit'); this.code = code } }
const exit = (code) => { throw new Exit(code) }
// Leave through process.exitCode, never process.exit(): on Windows Node asserts when it exits while a fetch is still closing.

async function main() {
const args = process.argv.slice(2)
const cmd = args[0]
const val = (n) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : undefined }
const api = (val('api') ?? loadConfig().API_BASE ?? 'http://localhost:8080').replace(/\/+$/, '')
const skip = (why) => { console.log('skipped: ' + why); exit(3) }

async function get(path) {
  try {
    const res = await fetch(api + path, { signal: AbortSignal.timeout(15000) })
    return { status: res.status, body: await res.json().catch(() => null) }
  } catch (e) {
    return { status: 0, error: e.cause?.code ?? e.message }
  }
}

if (cmd === 'status') {
  const r = await get('/api/v1/posts?size=1')
  if (!r.status) skip(`backend ${api} is unreachable (${r.error})`)
  console.log(`backend ${api} answers ${r.status}`)
  exit(r.status === 200 ? 0 : 2)
}

if (cmd === 'taxonomy') {
  const cfg = loadConfig()
  const lang = val('lang') ?? cfg.LANGUAGE ?? 'vi'
  // A snapshot of the real site (TAXONOMY_SNAPSHOT) stands in when the backend is unreachable, a request fails or it lists nothing. It is stale: flagged so that the names are reviewed.
  const snapshot = (why) => {
    const f = cfg.TAXONOMY_SNAPSHOT
    if (!f || !existsSync(f)) return null
    const s = JSON.parse(readFileSync(f, 'utf8'))
    return { api, fetchedAt: new Date().toISOString(), lang, source: 'snapshot', stale: true, snapshotDate: String(s._source ?? 'older date').slice(0, 80),
      note: `from a snapshot of the site, not live (${why}); names and slugs may have changed`,
      categories: (s.existingCategories ?? []).map((n) => ({ name: n, slug: slugify(n) })), tags: (s.existingTags ?? []).map((n) => ({ name: n, slug: slugify(n) })),
      series: s.existingSeries ?? [], postSlugs: s.existingPostSlugs ?? [] }
  }
  const write = (out) => {
    if (val('out')) { writeFileSync(val('out'), JSON.stringify(out, null, 2)); console.log(`taxonomy written to ${val('out')} (${out.source ?? 'live'}${out.stale ? ', STALE: review the names' : ''}): ${out.categories.length} categories, ${out.tags.length} tags, ${out.series.length} series, ${out.postSlugs.length} post slugs`) }
    else console.log(JSON.stringify(out, null, 2))
    exit(0)
  }
  const probe = await get('/api/v1/posts?size=1')
  if (!probe.status) {
    const s = snapshot(`backend ${api} is unreachable`)
    if (s) write(s)
    skip(`backend ${api} is unreachable (${probe.error}) and there is no snapshot; category, tags and slugs are unknown, leave them to the author`)
  }
  const failed = (path, r) => {
    const why = `request ${path} failed (${r.error ?? 'HTTP ' + r.status})`
    const s = snapshot(why)
    if (s) write(s)
    skip(`${why} and there is no snapshot; category, tags and slugs are unknown, leave them to the author`)
  }
  const items = async (path) => { const r = await get(path); if (r.status !== 200) failed(path, r); return r.body?.data ?? [] }
  const pick = (l, ...keys) => l.map((x) => Object.fromEntries(keys.map((k) => [k, x[k]])))
  const categories = pick(await items(`/api/v1/categories?lang=${lang}`), 'name', 'slug')
  const tags = pick(await items(`/api/v1/tags?lang=${lang}`), 'name', 'slug')
  const series = pick(await items(`/api/v1/series?lang=${lang}`), 'title', 'slug')
  const postSlugs = []
  for (let page = 0, pages = 1; page < pages && page < 50; page++) {
    const path = `/api/v1/posts?size=100&page=${page}`
    const r = await get(path)
    if (r.status !== 200) failed(path, r)
    pages = r.body?.pagination?.totalPages ?? 1
    for (const p of r.body?.data ?? []) postSlugs.push(p.slug)
  }
  if (!categories.length && !tags.length && !postSlugs.length) { const s = snapshot('the backend lists no published post'); if (s) write(s) }
  write({ api, fetchedAt: new Date().toISOString(), lang, source: 'live', note: 'only items with published posts are listed; drafts and their slugs are invisible here', categories, tags, series, postSlugs })
}

if (cmd === 'preview') {
  const paths = args.slice(1).filter((a, i, all) => !a.startsWith('--') && !(i > 0 && all[i - 1] === '--api'))
  if (!paths.length) { console.error('usage: node api.mjs preview <file.zip|file.md>... [--json] [--api url]'); exit(2) }
  const bearer = process.env.BLOG_ADMIN_TOKEN?.trim()
  if (!bearer) skip('env BLOG_ADMIN_TOKEN is not set (an admin or author access token is needed for the preview)')
  const probe = await get('/api/v1/posts?size=1')
  if (!probe.status) skip(`backend ${api} is unreachable (${probe.error})`)
  const form = new FormData()
  for (const p of paths) {
    if (!statSync(p).isFile()) { console.error('not a file: ' + p); exit(2) }
    const name = basename(p)
    form.append('file', new Blob([readFileSync(p)], { type: name.toLowerCase().endsWith('.zip') ? 'application/zip' : 'text/markdown' }), name)
  }
  let res
  try { res = await fetch(`${api}/api/v1/admin/post-import/preview`, { method: 'POST', headers: { authorization: `Bearer ${bearer}` }, body: form, signal: AbortSignal.timeout(120000) }) } catch (e) { console.error('preview request failed: ' + (e.cause?.code ?? e.message)); exit(2) }
  const text = await res.text()
  let body = null
  try { body = JSON.parse(text) } catch {}
  if (args.includes('--json')) { console.log(body ? JSON.stringify(body, null, 2) : text); exit(res.status === 200 ? (body?.data?.files?.some((f) => f.state === 'error') ? 1 : 0) : 2) }
  if (res.status !== 200) {
    const e = body?.error
    console.log(`HTTP ${res.status}  ${e?.code ?? '(no error code)'}  ${e?.message ?? text.slice(0, 200)}`)
    if (res.status === 401) console.log('the token is missing, wrong or older than 15 minutes: get a fresh one')
    exit(2)
  }
  const kib = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(2)} MiB` : n >= 1024 ? `${(n / 1024).toFixed(1)} KiB` : `${n} B`)
  const q = (s) => (s == null ? '(none)' : JSON.stringify(s))
  for (const f of body.data.files) {
    console.log(`[${f.position}] ${f.fileName}  ${kib(f.bytes)}  state=${f.state.toUpperCase()}  slug=${f.slug ?? '(none)'}${f.slugSource ? ` (from ${f.slugSource})` : ''}  lang=${f.language ?? '(invalid)'}`)
    const c = f.changes
    if (c) { for (const [l, ch] of [['title', c.title], ['description', c.description], ['category', c.category]]) if (ch && (ch.before != null || ch.after != null)) console.log(`      ${l}: ${q(ch.before)} -> ${q(ch.after)}`); console.log(`      tags: +${c.tagsAdded} -${c.tagsRemoved} =${c.tagsKept}   content ${c.contentDiffers ? 'differs' : 'same'}`) }
    if (f.pkg) console.log(`      package: ${f.pkg.entries} entries, ${f.pkg.assets} images (${kib(f.pkg.assetBytes)}), used ${f.pkg.usedAssets}, unused ${f.pkg.unusedAssets}, unsupported ${f.pkg.unsupportedItems}`)
    if (f.newCategories.length) console.log(`      new categories: ${f.newCategories.join(', ')}`)
    if (f.newTags.length) console.log(`      new tags: ${f.newTags.join(', ')}`)
    if (f.newSeries.length) console.log(`      new series: ${f.newSeries.join(', ')}`)
    if (f.problems.length) { console.log(`      problems (${f.problemsTotal}):`); for (const p of f.problems) console.log(`        - ${p.key ? `[${p.key}] ` : ''}${p.line != null ? `line ${p.line}: ` : ''}${p.message}`) }
    if (f.notes.length) console.log(`      notes: ${f.notes.map((n) => n.code + (n.key ? `(${n.key})` : '')).join(', ')}`)
    if (f.ignoredTotal) console.log(`      ignored keys: ${f.ignored.map((k) => `${k.name ?? '(unnamed)'}@${k.line}`).join(', ')}`)
  }
  const d = body.data
  console.log(`Total: ${d.files.length} file(s); in error: ${d.filesWithProblems.length ? d.filesWithProblems.join(',') : 'none'}; would create ${d.newCategoryCount} categories, ${d.newTagCount} tags, ${d.newSeriesCount} series`)
  exit(d.files.some((f) => f.state === 'error') ? 1 : 0)
}

console.error('usage: node api.mjs status | taxonomy [--lang vi] [--out file] | preview <file>... [--json]   (--api <url> to override the backend)')
exit(2)

}

main().catch((e) => { process.exitCode = e instanceof Exit ? e.code : (console.error(String(e && e.message || e)), 2) })
