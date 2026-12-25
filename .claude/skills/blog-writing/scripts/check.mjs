// Mechanical checks of one article folder. Prints findings by gate; exit 1 when there is at least one error.
//   node check.mjs <article folder | article.md> [--repo <project root>] [--taxonomy file.json] [--siblings slugA,slugB] [--deny term1,term2]
//                  [--no-blocks] [--json] | node check.mjs --self-test
// Covers the mechanical part of G0 (blocklist), G2, G3, G5 (claims.json ledger), G7 (voice bans), G8 (structure), G9 (front matter, package,
// links, images, blocks). The judgment part of every gate is not checked here (references/quality-gates.md).
import { existsSync, readFileSync, realpathSync, statSync } from 'node:fs'
import { basename, dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { fold, imageInfo, loadConfig, loadValidator, parseArticle, walkFiles } from './lib.mjs'

const GENERIC_SLUGS = new Set(['guide', 'guides', 'article', 'post', 'blog', 'notes', 'note', 'test', 'demo', 'tutorial', 'intro', 'introduction', 'untitled', 'draft', 'new-post', 'my-first-post', 'bai-viet', 'ghi-chu'])
const KEYS = ['title', 'slug', 'language', 'excerpt', 'category', 'tags', 'featured', 'status', 'translation_of', 'series', 'series_part', 'series_description', 'cover', 'cover_alt']
const NOT_WRITTEN = ['status', 'featured', 'translation_of']
const KINDS = ['fact', 'figure', 'experience', 'opinion', 'external']
const STATUSES = ['IMPLEMENTED', 'TESTED', 'PLANNED', 'ASSUMED']
const HEDGE = /(du kien|ke hoach|dinh (lam|dung|them)|\bse\b|gia thuyet|gia dinh|\bchua\b|not yet|not started|co the|nhieu kha nang|minh doan|\bdoan\b|theo (ghi chu|tai lieu|minh nho)|can kiem|\bneu\b|minh hoa|khong chac|hinh dung|planned|plan to|will |hypothes|assum|not (yet )?(measured|tested|verified|run|checked)|might|\bmay\b|could|likely|expect|illustrat|unverified|probably|i think)/
const AUTHOR_SOURCE = /^(conversation|user|git:|kb:|note:)/
// A number of speed, load or uptime: only a figure counts (the word "throughput" alone is a topic, not a measurement).
const PERF = /(\d\s?(ms|req\/s|rps|qps|tps)\b|\bp(50|75|90|95|99)\b|uptime[^.]{0,20}\d|\d[^.]{0,20}uptime|\d\s?(x|×)\s?(faster|nhanh)|nhanh gap\s?\d)/
const HIGHLIGHTED = new Set(['java', 'typescript', 'ts', 'tsx', 'javascript', 'js', 'python', 'py', 'bash', 'sh', 'shell', 'zsh', 'sql', 'json', 'yaml', 'yml', 'xml', 'diff', 'shellsession', 'console', 'go', 'rust', 'rs', 'html', 'css', 'dockerfile', 'toml', 'markdown', 'md', 'ini', 'properties', 'text'])
const BAN_VI = [['trong the gioi cong nghe', 'opener'], ['ban da bao gio', 'opener'], ['hay cung kham pha', 'opener'], ['ngay nay,', 'opener'], ['hy vong bai viet nay', 'closer'], ['chuc ban', 'closer'],
  ['manh me, linh hoat', 'cliche'], ['manh me va linh hoat', 'cliche'], ['giai phap toan dien', 'cliche'], ['toi uu hoa moi thu', 'cliche'], ['chung ta se cung', 'lecturing'], ['o bai viet nay', 'lecturing'], ['nhu da de cap o phan truoc', 'series navigation']]
const BAN_EN = [["in today's", 'opener'], ['fast-paced world', 'opener'], ["let's dive", 'opener'], ['delve into', 'cliche'], ['game-changer', 'cliche'], ['game changer', 'cliche'], ['unlock the power', 'cliche'],
  ['in conclusion', 'closer'], ['i hope this helps', 'closer'], ['hope you enjoyed', 'closer'], ['seamless', 'cliche'], ['as mentioned in the previous', 'series navigation']]
const BAD_HEADING = /^(gioi thieu|ket luan|tong ket|loi ket|van de|giai phap|tom tat|mo dau|loi noi dau|introduction|conclusion|summary|overview|the problem|the solution|wrapping up|final thoughts)$/
const TOC_HEADING = /(muc luc|table of contents|^toc$|noi dung bai viet|trong bai nay|in this article)/
const AUTHOR_HEADING = /^(tac gia|ve tac gia|about the author|lien he|dang ky nhan tin|theo doi|about me)/
const SERIES_NAV = /(phan\s*\d+\s*\/\s*\d+|part\s*\d+\s*(of|\/)\s*\d+|phan\s*\d+\s*cua\s*(series|chuoi|\d+)|(series|chuoi bai)[^.\n]{0,40}phan\s*\d+)/
const EMOJI = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{1F000}-\u{1F2FF}\u{FE0F}]/u
const FIRST_PERSON_VI = /\b(?:minh|chung minh)\s+(?:da|tung|thu|vua|moi|chon|quyet dinh|nhan ra|phat hien|bi|gap|mat|ngoi|lam|viet|dung|nghi|cho rang|thay|tin|nghieng|thich|uu tien|khuyen|luon|thuong|khong bao gio|hoc|biet|hieu)\b|\b(?:hoi (?:do|truoc)|luc do),?\s+minh\b/g
const FIRST_PERSON_EN = /\b(?:i|we)\s+(?:had|have|tried|ran|spent|chose|decided|found|noticed|hit|lost|built|used|learned|think|believe|prefer|always|never|usually|recommend|started|wrote|measured|tested|migrated|switched)\b|\bmy (?:team|experience|project)\b/g
const UNIT_WORD = '(?:ms|µs|milliseconds?|seconds?|secs?|minutes?|mins?|hours?|giay|gio|phut|kb|mb|gb|tb|kib|mib|gib|req\\/s|rps|qps|tps|vcpus?|cpus?|rpm|fps|usd|vnd|dong)'
const FIGURE = new RegExp(`\\b\\d+(?:[.,]\\d+)?\\s?${UNIT_WORD}\\b|\\b\\d+(?:[.,]\\d+)?\\s?(?:%|×)|\\b\\d+x\\b|\\b\\d+s\\b|\\bp(?:50|75|90|95|99)\\b|\\bv?\\d+\\.\\d+\\.\\d+\\b|[$€£]\\s?\\d`, 'g')

export function plain(text) {
  let t = text.normalize('NFC').replace(/\r\n?/g, '\n')
  t = t.replace(/^(\s{0,3})(`{3,}|~{3,})[^\n]*\n[\s\S]*?\n\s{0,3}\2[ \t]*$/gm, '\n') // fenced code
  t = t.replace(/^(:{3,})diagram\b([^\n]*)\n[\s\S]*?\n\1[ \t]*$/gm, ' $2 ') // raw diagram source goes; its title, alt and caption stay
  t = t.replace(/!\[[^\]]*\]\([^)]*\)/g, ' ').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/https?:\/\/\S+/g, ' ')
  t = t.replace(/^:{2,}[a-z-]+\{?(.*?)\}?\s*$/gm, ' $1 ').replace(/^:{3,}\s*$/gm, '\n')
  t = t.replace(/^#{1,6}\s+/gm, '').replace(/^\s*>\s?/gm, '').replace(/^\s*(?:[-+*]|\d+\.)\s+(?:\[[ xX]\]\s+)?/gm, '').replace(/[|`*_]/g, ' ').replace(/[\\]/g, '')
  return t.replace(/\s+/g, ' ').trim()
}

/** Letters and digits of s, lower-cased, with the index in s of each kept character: quotes are compared in this form. */
export function alnumMap(s) {
  let a = ''
  const idx = []
  for (let i = 0; i < s.length; i++) {
    if (!/[\p{L}\p{N}]/u.test(s[i])) continue
    const lc = s[i].toLowerCase()
    for (let k = 0; k < lc.length; k++) idx.push(i)
    a += lc
  }
  return { a, idx }
}

function* proseLines(lines, start) {
  let fence = null, diagram = null
  for (let i = start; i < lines.length; i++) {
    const line = lines[i]
    if (fence) { const m = line.match(/^\s{0,3}(`{3,}|~{3,})\s*$/); if (m && m[1][0] === fence[0] && m[1].length >= fence.length) fence = null; yield { i, line, kind: 'code' }; continue }
    if (diagram) { const m = line.match(/^(:{3,})\s*$/); if (m && m[1].length >= diagram) diagram = null; yield { i, line, kind: 'diagram' }; continue }
    const f = line.match(/^\s{0,3}(`{3,}|~{3,})(.*)$/)
    if (f) { fence = f[1]; yield { i, line, kind: 'fence-open', info: f[2].trim() }; continue }
    const d = line.match(/^(:{3,})diagram\b/)
    if (d) { diagram = d[1].length; yield { i, line, kind: 'directive' }; continue }
    yield { i, line, kind: /^:{2,}[a-z]/.test(line) ? 'directive' : /^:{3,}\s*$/.test(line) ? 'close' : 'prose' }
  }
}

export function loadBlocklists(cfg, extraDeny = []) {
  const sections = { leak: [], warn: [], allow: [] }
  const found = []
  const missing = []
  const mk = (t) => { let exc = null; const m = t.match(/\s+@except\s+([0-9, ]+)$/); if (m) t = t.slice(0, m.index).trimEnd(); if (t.startsWith('re:')) return { rx: new RegExp(t.slice(3)), label: t.slice(0, 4) + '…', re: true }; const f = fold(t); return { rx: new RegExp(`(?<![a-z0-9])${f.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}${/[-_]$/.test(f) ? '' : '(?![a-z0-9])'}`), label: f.slice(0, 2) + '***' } }
  for (const file of cfg.list('BLOCKLISTS')) {
    if (!existsSync(file)) { missing.push(file); continue }
    found.push(file)
    let cur = file.endsWith('personal-data.txt') ? 'leak' : null
    for (const raw of readFileSync(file, 'utf8').split(/\r?\n/)) {
      const t = raw.trim()
      if (!t || t.startsWith('#')) continue
      const sec = t.match(/^\[(leak|warn|allow)\]$/)
      if (sec) { cur = sec[1]; continue }
      if (cur) { try { sections[cur].push(mk(t)) } catch {} }
    }
  }
  for (const t of extraDeny) sections.leak.push(mk(t))
  return { sections, found, missing }
}

export function scanLeaks(lines, bl) {
  const errors = [], warns = []
  lines.forEach((text, i) => {
    // The scheme of a URL ("https://") is masked so that a path-shaped rule does not fire on it; the rest of the address is still scanned.
    let f = fold(text).replace(/\bhttps?:\/\//g, (m) => m.slice(0, -3) + '   ')
    for (const a of bl.sections.allow) f = f.replace(new RegExp(a.rx.source, 'g'), (m) => ' '.repeat(m.length))
    for (const [sec, bucket] of [['leak', errors], ['warn', warns]]) {
      for (const t of bl.sections[sec]) {
        const m = t.rx.exec(f)
        // A pattern rule shows the text it matched in the article; a literal term stays masked so the private term is not echoed.
        if (m) bucket.push({ line: i + 1, label: t.label, ...(t.re ? { match: m[0].slice(0, 30) } : {}) })
      }
    }
  })
  return { errors, warns }
}

export async function check(target, opts = {}) {
  const cfg = loadConfig()
  const file = existsSync(target) && statSync(target).isDirectory() ? join(target, 'article.md') : target
  const dir = dirname(resolve(file))
  const findings = []
  const add = (gate, level, code, msg, line) => findings.push({ gate, level, code, msg, ...(line ? { line } : {}) })
  const stats = {}
  if (!existsSync(file)) { add('G9', 'error', 'no-article', 'article.md not found'); return { findings, stats, ok: false } }
  const raw = readFileSync(file)
  let text = raw.toString('utf8')
  if (raw[0] === 0xef && raw[1] === 0xbb && raw[2] === 0xbf) add('G9', 'error', 'bom', 'the file starts with a byte order mark')
  if (raw.length > 262144) add('G9', 'error', 'article-size', `article.md is ${raw.length} bytes (limit 262144)`)
  if (/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(text)) add('G9', 'error', 'control-chars', 'control characters in the file')
  if (text.normalize('NFC') !== text) add('G9', 'warn', 'nfc', 'text is not NFC-normalised (the importer normalises it)')
  const art = parseArticle(text)
  const { keys, lines } = art
  for (const e of art.errors) add('G9', 'error', 'front-matter', e)
  const body = art.bodyStart
  if (body >= lines.length || lines.slice(body).every((l) => l.trim() === '')) add('G9', 'error', 'empty-body', 'the body is empty')

  // ---- front matter (G9)
  for (const k of Object.keys(keys)) {
    if (NOT_WRITTEN.includes(k)) add('G9', 'error', 'ignored-key', `the key "${k}" is ignored by the import; do not write it`, art.firsts[k])
    else if (!KEYS.includes(k)) add('G9', 'error', 'unknown-key', `unknown or capitalised key "${k.slice(0, 32)}" (keys are lower case)`, art.firsts[k])
    else if (/^["'\[]/.test(keys[k])) add('G9', 'error', 'quoted-value', `the value of "${k}" starts with a quote or bracket; the importer keeps it as part of the value`, art.firsts[k])
  }
  const lang = keys.language
  const title = keys.title ?? ''
  const slug = keys.slug ?? ''
  const excerpt = keys.excerpt ?? ''
  if (!title) add('G9', 'error', 'title', 'title is missing')
  else { if (title.length > 255) add('G9', 'error', 'title', 'title is longer than 255 characters'); else if ([...title].length > 65) add('G9', 'warn', 'title-length', `title has ${[...title].length} characters (aim for 65 or fewer: the page adds no suffix and a result shows one line)`) }
  if (!slug) add('G9', 'error', 'slug', 'slug is missing (always write it)')
  else {
    if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug)) add('G9', 'error', 'slug', 'slug must be lower case ASCII letters, digits and single hyphens')
    if (slug.length > 60) add('G9', 'warn', 'slug-length', `slug has ${slug.length} characters (about 60 or fewer reads better)`)
    if (GENERIC_SLUGS.has(slug)) add('G9', 'error', 'slug-generic', `slug "${slug}" is a bare word; an existing post could own it and the import would update that post`)
    else if (slug.split('-').length < 2) add('G9', 'warn', 'slug-short', 'a one-word slug is likely to collide; use three to seven words')
  }
  if (!['vi', 'en'].includes(lang)) add('G9', 'error', 'language', 'language must be written and be vi or en')
  if (!excerpt) add('G9', 'error', 'excerpt', 'excerpt is missing: it is the meta description, the card text and the feed text')
  else {
    const n = [...excerpt].length
    if (n > 1000) add('G9', 'error', 'excerpt', 'excerpt is longer than 1000 characters')
    else if (n < 100 || n > 400) add('G9', 'warn', 'excerpt-length', `excerpt has ${n} characters (aim for 150 to 300; the editor warns outside 100 to 400)`)
    if (/^(bai viet nay|in this (article|post))/.test(fold(excerpt))) add('G9', 'warn', 'excerpt-opener', 'the excerpt opens with "this article"; state the promise instead')
  }
  const tags = (keys.tags ?? '').split(',').map((t) => t.trim()).filter(Boolean)
  if (!keys.category) add('G9', 'warn', 'category', 'no category: the post cannot be published until the administrator picks one')
  if (tags.length === 0) add('G9', 'warn', 'tags', 'no tags (three to five fit most articles)')
  else {
    if (tags.length > 20) add('G9', 'error', 'tags', 'more than 20 tags')
    else if (tags.length < 3 || tags.length > 5) add('G9', 'warn', 'tags-count', `${tags.length} tags (three to five expected)`)
    if (new Set(tags.map((t) => t.toLowerCase())).size !== tags.length) add('G9', 'error', 'tags', 'duplicate tags')
    for (const t of tags) if ([...t].length > 100 || /["'\[\]]/.test(t)) add('G9', 'error', 'tags', `bad tag "${t.slice(0, 30)}"`)
  }
  const trio = ['series', 'series_part', 'series_description'].filter((k) => k in keys)
  if (trio.length && trio.length !== 3) add('G9', 'error', 'series', `series keys must be all three or none (found: ${trio.join(', ')})`)
  if (trio.length === 3) {
    if (!/^\d{1,4}$/.test(keys.series_part) || +keys.series_part < 1 || +keys.series_part > 1000) add('G9', 'error', 'series', 'series_part must be digits from 1 to 1000')
    if (!keys.series_description || keys.series_description.length > 2000) add('G9', 'error', 'series', 'series_description must be one non-empty line of at most 2000 characters')
  }

  // taxonomy (optional)
  let taxonomy = null
  const taxFile = opts.taxonomy ?? (existsSync(join(dir, 'taxonomy.json')) ? join(dir, 'taxonomy.json') : null)
  if (taxFile && existsSync(taxFile)) { try { taxonomy = JSON.parse(readFileSync(taxFile, 'utf8')) } catch { add('G9', 'warn', 'taxonomy', 'taxonomy.json could not be read') } }
  const slugSet = new Set([...(taxonomy?.postSlugs ?? []), ...(opts.siblings ?? [])])
  if (taxonomy) {
    if (slug && (taxonomy.postSlugs ?? []).includes(slug)) add('G9', 'error', 'slug-taken', `slug "${slug}" is the slug of a published post: the import would update that post`)
    const cats = new Set((taxonomy.categories ?? []).map((c) => c.name.toLowerCase()))
    const tg = new Set((taxonomy.tags ?? []).map((c) => c.name.toLowerCase()))
    const newTags = tags.filter((t) => !tg.has(t.toLowerCase()))
    const staleNote = taxonomy.stale ? ' [the taxonomy is a stale snapshot: the name may already exist on the site; mark NEEDS_REVIEW]' : ''
    if (keys.category && !cats.has(keys.category.toLowerCase())) add('G9', 'info', 'new-category', `category "${keys.category}" does not exist yet and will be created (cap: one per article)${staleNote}`)
    if (newTags.length) add('G9', newTags.length > 3 ? 'warn' : 'info', 'new-tags', `${newTags.length} new tag(s) will be created: ${newTags.join(', ')} (cap: three per article)${staleNote}`)
    if (taxonomy.stale) add('G9', 'info', 'stale-taxonomy', `the taxonomy comes from a snapshot (${String(taxonomy.snapshotDate ?? 'older date')}), not from the live site`)
  } else add('G9', 'info', 'no-taxonomy', 'no taxonomy.json: slug collisions, link targets and existing names were not checked (api.mjs taxonomy)')

  // ---- body scan (G7, G8, G9)
  const words = (() => { const p = plain(lines.slice(body).join('\n')); return p ? p.split(' ').length : 0 })()
  stats.words = words
  const headings = []
  const blocksUsed = {}
  const refs = []
  const links = []
  const paragraphs = []
  const wholeParagraphs = [] // every line of each prose paragraph, for the sentence count
  let open = null
  let prevBlank = true, codeLines = 0, proseWords = 0
  const codeText = []
  const hasOpenIssue = []
  for (const { i, line, kind, info } of proseLines(lines, body)) {
    const ln = i + 1
    if (kind !== 'prose') open = null
    if (kind === 'code') { codeLines++; codeText.push(line); prevBlank = false; continue }
    if (kind === 'fence-open') {
      const label = (info.split(/\s+/)[0] ?? '').toLowerCase()
      if (!label) add('G9', 'error', 'fence-label', 'code fence without a language label (write text when there is no language)', ln)
      else if (!HIGHLIGHTED.has(label)) add('G9', 'warn', 'fence-label', `fence label "${label.slice(0, 20)}" is not highlighted (plain text); use text and title="..."`, ln)
      prevBlank = false
      continue
    }
    if (kind === 'diagram') { prevBlank = false; continue }
    if (kind === 'directive' || kind === 'close') {
      const m = line.match(/^:{2,}([a-z][a-z-]*)(.*)$/)
      if (m) {
        blocksUsed[m[1]] = (blocksUsed[m[1]] ?? 0) + 1
        for (const s of m[2].matchAll(/\bsrc="([^"]+)"/g)) refs.push({ ln, path: s[1], alt: /\balt="[^"]*\S[^"]*"/.test(m[2]), block: true })
      }
      prevBlank = false
      continue
    }
    const s = line.trim()
    const h = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/)
    if (h) {
      const level = h[1].length, fh = fold(h[2]).trim().replace(/[:.]$/, '')
      headings.push({ ln, level, text: h[2] })
      if (level === 1) add('G9', 'error', 'h1', 'H1 in the body (the title comes from the front matter; the page draws the only h1)', ln)
      if (level >= 5) add('G9', 'warn', 'heading-depth', 'heading deeper than ####', ln)
      if (TOC_HEADING.test(fh)) add('G9', 'error', 'toc', 'table of contents heading (the page draws it)', ln)
      if (AUTHOR_HEADING.test(fh)) add('G9', 'error', 'footer', 'author or footer section (the page provides it)', ln)
      if (BAD_HEADING.test(fh)) add('G7', 'error', 'generic-heading', `generic heading "${h[2].slice(0, 30)}": a heading is a clause or a concrete question`, ln)
    }
    if (s === '' || h || /^([-*+]\s|\d+\.\s|\||>)/.test(s)) open = null
    else if (open) open.text += ' ' + s
    else wholeParagraphs.push((open = { ln, text: s }))
    if (s === '') { prevBlank = true; continue }
    if (prevBlank && !h && !/^([-*+]|\d+\.|\||>)\s/.test(s)) paragraphs.push({ ln, text: s })
    prevBlank = false
    if (!/^\s*\|/.test(line)) proseWords += plain(line).split(' ').filter(Boolean).length
    const noCode = line.replace(/`[^`]*`/g, ' ')
    for (const m of noCode.matchAll(/!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)/g)) refs.push({ ln, path: m[2], alt: m[1].trim().length > 0, block: false })
    for (const m of noCode.matchAll(/(?<!!)\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)/g)) links.push({ ln, text: m[1], target: m[2] })
    if (/<\s*(script|style|iframe|object|embed)(?![a-z0-9])/i.test(noCode) || /<[a-z][^>]*\son[a-z]+\s*=/i.test(noCode) || /(javascript|vbscript):/i.test(noCode)) add('G9', 'error', 'unsafe-html', 'script, style, iframe, object, embed, an event handler or a javascript: address in the text (the package scan refuses it; put it in code)', ln)
    for (const m of noCode.matchAll(/<\/?\s*([a-z][a-z0-9-]*)\b[^>]*>/gi)) if (!['kbd', 'sub', 'sup', 'dl', 'dt', 'dd'].includes(m[1].toLowerCase())) { add('G9', 'warn', 'html-dropped', `HTML tag <${m[1]}> is dropped by the sanitiser (only kbd, sub, sup, dl, dt, dd render)`, ln); break }
    const f = fold(line)
    if (SERIES_NAV.test(f)) add('G7', 'error', 'series-nav', 'series navigation text in the body (the page draws it)', ln)
    if (EMOJI.test(line)) add('G7', 'error', 'emoji', 'emoji', ln)
    if (lang === 'vi' && /(^|[^\p{L}])tôi(?![\p{L}])/iu.test(line.normalize('NFC').replace(/`[^`]*`/g, ' '))) add('G7', 'error', 'toi', 'use "mình", not "tôi", in a Vietnamese article', ln)
    for (const [ph, why] of lang === 'en' ? BAN_EN : BAN_VI) if (f.includes(ph)) add('G7', 'error', 'banned-phrase', `banned ${why}: "${ph}"`, ln)
    if (/^(tom lai|in short)\b/.test(f)) add('G7', 'warn', 'tom-lai', 'paragraph starts with "Tóm lại": keep only if it adds value', ln)
  }
  stats.codeLines = codeLines
  stats.blocks = blocksUsed
  stats.headings = headings.length
  if (blocksUsed.callout > 3) add('G8', 'warn', 'callouts', `${blocksUsed.callout} callouts (three at most)`)
  for (const p of wholeParagraphs) { const n = plain(p.text).split(/(?<=[.!?])\s+/).length; if (n > 5) add('G8', 'warn', 'paragraph-length', `a paragraph has ${n} sentences (two to five)`, p.ln) }
  if (paragraphs.length) {
    const first = fold(paragraphs[0].text), last = fold(paragraphs[paragraphs.length - 1].text)
    for (const [ph, why] of [...BAN_VI, ...BAN_EN]) if (why === 'opener' && first.startsWith(ph)) add('G7', 'error', 'banned-opener', 'the article opens with a banned opener', paragraphs[0].ln)
    if (/^(tom lai|hy vong|cam on ban|chuc ban|in conclusion|i hope)/.test(last)) add('G7', 'error', 'banned-closer', 'the article ends with a banned closer', paragraphs[paragraphs.length - 1].ln)
  }
  const toc = headings.filter((h) => h.level >= 2 && h.level <= 4).length
  if (toc < 3 && words > 600) add('G9', 'info', 'toc-count', `${toc} heading(s) of level 2 to 4: the page shows a table of contents from three`)
  if (!headings.some((h) => h.level === 2) && words > 300) add('G8', 'warn', 'no-h2', 'no ## heading in a body of more than 300 words')
  const seenH = new Set()
  headings.forEach((h, k) => {
    const key = fold(h.text)
    if (seenH.has(key)) add('G8', 'warn', 'duplicate-heading', `duplicate heading "${h.text.slice(0, 40)}"`, h.ln)
    seenH.add(key)
    const next = headings[k + 1]
    const bodyBetween = lines.slice(h.ln, next ? next.ln - 1 : lines.length).join('').trim()
    if (!bodyBetween) add('G8', 'warn', 'empty-section', `the section "${h.text.slice(0, 40)}" has no text`, h.ln)
  })
  stats.proseWords = proseWords
  if (proseWords < 300) add('G8', 'info', 'short', `${proseWords} prose words: fine for a short note, thin for a deep dive`)
  if (proseWords > 2000) add('G8', 'info', 'long', `${proseWords} prose words (${words} with tables, metrics and appendices; code excluded): the deep-dive target is 1,100 to 1,800 prose words; split into a series only if it is more than one question`)
  const sentencesSeen = new Map()
  for (const p of paragraphs) for (const s of p.text.split(/(?<=[.!?])\s+/)) { const k = fold(s).replace(/\W+/g, ' ').trim(); if (k.length > 40) { if (sentencesSeen.has(k)) add('G8', 'warn', 'repeat', 'a sentence is repeated', p.ln); sentencesSeen.set(k, 1) } }

  // language detection
  const letters = (lines.slice(body).join(' ').match(/\p{L}/gu) ?? []).length
  const vnLetters = (lines.slice(body).join(' ').match(/[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]/gi) ?? []).length
  if (letters > 200) {
    const ratio = vnLetters / letters
    if (lang === 'vi' && ratio < 0.04) add('G9', 'error', 'language-mismatch', 'language is vi but the body does not look Vietnamese')
    if (lang === 'en' && ratio > 0.01) add('G9', 'error', 'language-mismatch', 'language is en but the body contains Vietnamese text')
  }

  // ---- images and package (G9)
  const assets = walkFiles(join(dir, 'assets'), 'assets/')
  const assetNames = new Set(assets.map((a) => a.name))
  const used = new Set()
  for (const r of refs) {
    const p = r.path
    if (/^(https:|\/|#|\?)/.test(p)) { if (/^https:/.test(p)) add('G9', 'warn', 'external-image', 'an https image is not stored by the import; put the file in the package', r.ln); else if (/^\//.test(p)) add('G9', 'warn', 'abs-image', 'an absolute path only works for an image already on the site; use a package file', r.ln); continue }
    if (/^http:/.test(p)) { add('G9', 'error', 'http-image', 'http: images are not allowed', r.ln); continue }
    let dec = p; try { dec = decodeURIComponent(p) } catch {}
    dec = dec.normalize('NFC')
    if (dec.includes('..') || dec.includes('\\')) add('G9', 'error', 'image-path', 'an image path may not climb out of the package or use backslashes', r.ln)
    else if (!assetNames.has(dec)) add('G9', 'error', 'image-missing', `the image "${dec.slice(0, 60)}" is not in the package (names are case-sensitive; folder is assets/)`, r.ln)
    else used.add(dec)
    if (!r.alt) add('G9', 'error', 'alt-missing', 'every image needs alternative text that says what it shows', r.ln)
  }
  const cover = keys.cover
  if (cover) {
    used.add(cover)
    if (!assetNames.has(cover)) add('G9', 'error', 'cover-missing', `cover "${cover}" is not in the package`)
    else {
      const info = imageInfo(readFileSync(join(dir, cover)))
      if (!info) add('G9', 'error', 'cover-format', 'the cover is not a JPEG, PNG or WebP image')
      else if (info.width < 1200) add('G9', 'warn', 'cover-size', `the cover is ${info.width} px wide (1200 or more, ideally 2400)`)
      if (statSync(join(dir, cover)).size > 4 * 1024 * 1024) add('G9', 'error', 'cover-bytes', 'the cover is larger than 4 MiB')
    }
    if (!keys.cover_alt) add('G9', 'error', 'cover-alt', 'cover needs cover_alt (what the image shows, up to 300 characters)')
    else if (keys.cover_alt.length > 300) add('G9', 'error', 'cover-alt', 'cover_alt is longer than 300 characters')
  } else if (keys.cover_alt) add('G9', 'warn', 'cover-alt', 'cover_alt without cover is ignored')
  for (const a of assets) {
    if (/\.md$/i.test(a.name)) add('G9', 'error', 'asset-md', `${a.name}: a Markdown file under assets/ makes the package refuse`)
    else if (!/^assets\/[a-z0-9._-]+$/.test(a.name)) add('G9', 'error', 'asset-name', `${a.name}: use lower case ASCII letters, digits, "-", "_" and "."`)
    if (!used.has(a.name)) add('G9', 'warn', 'asset-unused', `${a.name} is not used and would not be stored`)
  }
  const total = assets.reduce((n, a) => n + statSync(a.path).size, 0) + raw.length
  if (total > 3.9 * 1024 * 1024) add('G9', 'warn', 'package-size', `article plus assets are ${(total / 1048576).toFixed(1)} MiB before zipping (the package limit is 4 MiB)`)
  stats.images = refs.length

  // ---- links (G9)
  const external = []
  for (const l of links) {
    const t = l.target
    const m = t.match(/^\/(vi|en)\/posts\/([^#?/]+)/)
    if (m) {
      if (taxonomy || slugSet.size) { if (!slugSet.has(m[2])) add('G9', taxonomy?.stale ? 'warn' : 'error', 'link-target', `link to /${m[1]}/posts/${m[2]}: no such slug in the taxonomy or the sibling parts`, l.ln) }
      else add('G9', 'warn', 'link-unverified', `link to /${m[1]}/posts/${m[2]} could not be verified (no taxonomy)`, l.ln)
    } else if (/^\/posts\//.test(t) || /^\/(vi|en)\//.test(t) === false && /^\/[^/]/.test(t) && /posts/.test(t)) add('G9', 'error', 'link-form', 'internal links are /<lang>/posts/<slug>', l.ln)
    else if (/^\/(?!\/)/.test(t)) add('G9', 'warn', 'internal-link', `internal link ${t.slice(0, 50)}: confirm the page exists`, l.ln)
    else if (/^https?:/.test(t)) external.push(t)
    if (/^(click here|here|tai day|bam vao day|xem them|link)$/.test(fold(l.text).trim())) add('G9', 'warn', 'link-text', 'link text should say what it points to', l.ln)
  }
  if (external.length) add('G9', 'info', 'external-links', `${external.length} external link(s): each must be an official page you opened this session`)

  // ---- blocks (G9)
  if (!opts.noBlocks) {
    try {
      // The block validator is always built from the blog repository (BLOG_REPO or --blog); --repo is only the root of the claim sources.
      const v = await loadValidator(opts.blog ?? cfg.BLOG_REPO)
      if (!v) add('G9', 'warn', 'validator-missing', 'the block validator could not be built (no frontend toolchain found): block syntax is UNCHECKED, review it by hand')
      else {
        const problems = v.validateBlocks(lines.slice(body).join('\n'))
        for (const p of problems) add('G9', 'error', 'block-' + p.code, p.message.slice(0, 220), p.line + body)
        stats.blockCount = v.countBlocks(lines.slice(body).join('\n'))
        stats.validator = v.source
      }
    } catch (e) { add('G9', 'warn', 'validator-failed', 'the block validator failed to run: ' + String(e.message).slice(0, 120)) }
  }

  // ---- blocklist scan (G0)
  const bl = loadBlocklists(cfg, opts.deny ?? [])
  for (const f of bl.missing) add('G0', 'error', 'blocklist-missing', `blocklist file not found: ${f}: the provenance scan is incomplete`)
  if (!bl.found.length && !bl.missing.length) add('G0', 'error', 'blocklist-missing', 'BLOCKLISTS lists no file: the provenance scan did not run')
  const claimsPath = join(dir, 'claims.json')
  // claims.json is scanned through its quotes and evidence texts only: its sources are paths and URLs, not prose.
  let claimTexts = []
  try { claimTexts = existsSync(claimsPath) ? (JSON.parse(readFileSync(claimsPath, 'utf8')).claims ?? []).flatMap((c) => [String(c.quote ?? ''), String(c.evidence ?? '')]) : [] } catch {}
  const leakTargets = [lines, claimTexts, [basename(dir)]]
  const names = ['article.md', 'a quote or evidence text of claims.json (nth text, not a line)', 'folder name']
  const shown = (e) => `"${e.label}"${e.match ? ` (matched "${e.match}")` : ''}`
  leakTargets.forEach((ls, k) => { const r = scanLeaks(ls, bl); for (const e of r.errors) add('G0', 'error', 'blocklist', `blocklist term ${shown(e)} in ${names[k]}`, e.line); for (const w of r.warns) add('G0', 'warn', 'blocklist-review', `review term ${shown(w)} in ${names[k]}`, w.line) })

  // ---- ledger (G2, G3, G5)
  const claimsToConfirm = []
  let claims = null
  if (!existsSync(claimsPath)) add('G2', 'error', 'claims-missing', 'claims.json is missing: every fact, figure and first-person experience needs a row')
  else {
    try { claims = JSON.parse(readFileSync(claimsPath, 'utf8')) } catch (e) { add('G2', 'error', 'claims-json', 'claims.json is not valid JSON: ' + e.message.slice(0, 80)) }
  }
  if (claims) {
    const doc = plain([title, excerpt, ...lines.slice(body)].join('\n'))
    const docMap = alnumMap(doc)
    const codeAlnum = alnumMap(codeText.join('\n')).a
    const prov = claims.provenance
    if (!['own', 'third-party', 'unknown'].includes(prov)) add('G2', 'error', 'provenance', 'claims.json needs "provenance": own, third-party or unknown')
    else if (prov !== 'own' && !/minh hoa|illustrat|khong phai he thong that|not a real system/.test(fold(doc))) add('G2', 'warn', 'provenance-label', 'provenance is not own: label examples "ví dụ minh hoạ" (or "illustrative example") in the text')
    if (prov && prov !== 'own') claimsToConfirm.push(`provenance is ${prov}: the author should confirm the project may be written about`)
    const spans = []
    const ids = new Set()
    for (const c of claims.claims ?? []) {
      const tag = `claim ${c.id ?? '?'}`
      if (!c.id || ids.has(c.id)) add('G2', 'error', 'claim-id', `${tag}: id missing or repeated`)
      ids.add(c.id)
      if (!KINDS.includes(c.kind)) add('G2', 'error', 'claim-kind', `${tag}: kind must be one of ${KINDS.join(', ')}`)
      if (!STATUSES.includes(c.status)) add('G2', 'error', 'claim-status', `${tag}: status must be one of ${STATUSES.join(', ')}`)
      const q = plain(c.quote ?? '')
      // The quote is matched on its letters and digits only, so table pipes, bold, backticks and list markers do not matter.
      const qa = alnumMap(q)
      if (qa.a.length < 10) { add('G2', 'error', 'claim-quote', `${tag}: quote must hold at least 12 characters of the article`); continue }
      let found = false
      if (c.anchor === 'code') {
        found = codeAlnum.includes(qa.a)
        if (!found) add('G2', 'error', 'claim-orphan', `${tag}: quote not found in any code fence of the article ("${q.slice(0, 40)}…")`)
      } else {
        let at = docMap.a.indexOf(qa.a)
        while (at >= 0) { spans.push([docMap.idx[at], docMap.idx[at + qa.a.length - 1] + 1]); found = true; at = docMap.a.indexOf(qa.a, at + 1) }
        if (!found) add('G2', 'error', 'claim-orphan', `${tag}: quote not found in the article ("${q.slice(0, 40)}…"); a fact that lives only in a code fence needs "anchor": "code"`)
      }
      const src = String(c.source ?? '')
      if (!src) add('G2', 'error', 'claim-source', `${tag}: source is missing`)
      const qf = fold(q)
      if (c.status === 'IMPLEMENTED' && c.kind !== 'experience' && c.kind !== 'opinion') {
        if (src === 'knowledge') add('G2', 'error', 'claim-status', `${tag}: IMPLEMENTED cannot rest on "knowledge"`)
        else if (src === 'conversation' || src === 'user') add('G2', 'warn', 'claim-weak', `${tag}: IMPLEMENTED rests only on what was said; open the code if it exists`)
        else if (/^[^;]*\.(md|markdown|txt|rst)(:[\d,\- ]+)?(;|$)/i.test(src) && PERF.test(qf)) add('G5', 'error', 'perf-figure-prose', `${tag}: a README, changelog or other prose file is not a measurement of speed, load or uptime: run it and use TESTED with the command, or drop the claim`)
      }
      // A source that looks like a path is checked whatever the status; several sources are separated by ";", several line ranges by ",".
      if (src && !/^(conversation|user|knowledge|git:|kb:|doc:|note:)/.test(src) && /[\\/]|\.[a-z0-9]{1,5}(:|;|$)/i.test(src) && !/\s/.test(src.replace(/;\s*/g, ';'))) {
        for (const one of src.split(';').map((s) => s.trim()).filter(Boolean)) {
          const m = one.match(/^(.+?)(?::([\d,\- ]+))?$/)
          const abs = /^([A-Za-z]:[\\/]|\/)/.test(m[1])
          // --repo may list several roots separated by commas (the project, and the folder that holds its private notes).
          const roots = String(opts.repo ?? '').split(',').map((s) => s.trim()).filter(Boolean)
          const candidates = abs ? [m[1]] : roots.map((r) => join(r, m[1]))
          if (!candidates.length) { add('G2', 'info', 'claim-path-unchecked', `${tag}: source path ${m[1]} not checked (--repo not given)`); continue }
          const p = candidates.find((c) => existsSync(c))
          if (!p) { add('G2', 'error', 'claim-path', `${tag}: source ${m[1]} does not exist${abs ? '' : ' under any --repo root'}`); continue }
          if (m[2] && statSync(p).isFile()) {
            const last = Math.max(...m[2].split(/[,\- ]+/).filter(Boolean).map(Number))
            if (last > readFileSync(p, 'utf8').split('\n').length) add('G2', 'error', 'claim-line', `${tag}: source line ${last} is beyond the end of ${m[1]}`)
          }
        }
      }
      if (c.status === 'TESTED') {
        const ev = String(c.evidence ?? '')
        if (ev.length < 10 || !/\d{4}-\d{2}-\d{2}/.test(ev) || /not run|chua chay|n\/a/i.test(ev)) add('G2', 'error', 'claim-evidence', `${tag}: TESTED needs evidence: the command, the outcome and the date (yyyy-mm-dd)`)
      }
      if (c.status === 'PLANNED' || c.status === 'ASSUMED') {
        if (!HEDGE.test(qf)) add('G2', 'error', 'claim-wording', `${tag}: ${c.status} must read as a plan or a guess (e.g. "dự kiến", "giả thuyết", "chưa kiểm"), not as done`)
        claimsToConfirm.push(`${c.status}: ${q.slice(0, 80)}`)
      }
      if (c.kind === 'experience' || c.kind === 'opinion') {
        if (!AUTHOR_SOURCE.test(src)) add('G3', 'error', 'experience-source', `${tag}: the author's ${c.kind} needs a source of conversation, user, git:, kb: or note:<path> (a record the author wrote)`)
        if (src.startsWith('note:')) claimsToConfirm.push(`author note: ${q.slice(0, 70)}: confirm the author wrote ${src.slice(5, 60)}`)
        if (c.status === 'ASSUMED') add('G3', 'error', 'experience-assumed', `${tag}: an ${c.kind} cannot be ASSUMED: delete it, write it neutrally, or get the author's word`)
      }
      if (c.kind === 'external') {
        if (src === 'knowledge') { if (!HEDGE.test(qf)) add('G5', 'error', 'external-unhedged', `${tag}: a third-party fact from memory must be hedged ("cần kiểm lại") or checked against the official doc`); claimsToConfirm.push(`external from memory: ${q.slice(0, 80)}`) }
        else if (!/^doc:https?:\/\//.test(src)) add('G5', 'error', 'external-source', `${tag}: an external fact needs source doc:<url> (opened this session) or "knowledge" with hedged wording`)
        else if (!/\d{4}-\d{2}-\d{2}/.test(String(c.evidence ?? ''))) add('G5', 'warn', 'external-date', `${tag}: say in evidence when the page was fetched`)
      }
    }
    const covered = (pos) => spans.some(([a, b]) => pos >= a && pos < b)
    // first-person experience without a row (G3)
    const fp = lang === 'en' ? FIRST_PERSON_EN : FIRST_PERSON_VI
    const docFold = fold(doc)
    // fold() keeps length for these scripts (NFD then marks stripped); recompute on the folded string and map by index only when the lengths agree.
    const aligned = docFold.length === doc.length
    for (const m of docFold.matchAll(fp)) {
      if (aligned ? !covered(m.index) : !spans.length) add('G3', 'error', 'experience-uncovered', `a first-person statement ("${doc.slice(m.index, m.index + 28)}…") has no row in claims.json`)
    }
    // figures without a row (G5)
    for (const m of doc.matchAll(FIGURE)) if (!covered(m.index)) add('G5', 'error', 'figure-uncovered', `the figure "${m[0].trim()}" has no row in claims.json: source it, hedge it or remove it`)
    const ABS = lang === 'en' ? /\b(always|never|guaranteed|definitely|perfectly|100%)\b/g : /\b(luon luon|chac chan|khong bao gio|tuyet doi|hoan toan|100%)\b/g
    if (aligned) for (const m of docFold.matchAll(ABS)) if (!covered(m.index)) add('G5', 'warn', 'absolute', `an absolute ("${doc.slice(m.index, m.index + 24)}…") needs a check or a hedge, or a ledger row that backs it`)
    stats.claims = (claims.claims ?? []).length
    stats.byStatus = Object.fromEntries(STATUSES.map((s) => [s, (claims.claims ?? []).filter((c) => c.status === s).length]))
    if (!aligned) add('G3', 'info', 'fold-misaligned', 'the folded text changed length; first-person coverage is checked loosely')
  }
  stats.claimsToConfirm = claimsToConfirm
  const ok = !findings.some((f) => f.level === 'error')
  return { file: file.replace(/\\/g, '/'), ok, stats, findings }
}

// ---------------------------------------------------------------- self test
async function selfTest() {
  const fails = []
  const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) fails.push(`${m}: got ${JSON.stringify(a)}`) }
  eq(plain('Hello **world**, see [docs](https://x.y/z) and `code`.\n\n```js\nvar p95 = 1\n```\n'), 'Hello world , see docs and code .', 'plain strips markup and fences')
  eq([...'Latency p95 is 40 ms, 3x faster, v1.2.3 and 12 %'.matchAll(FIGURE)].map((m) => m[0].trim()), ['p95', '40 ms', '3x', 'v1.2.3', '12 %'], 'figure tokens')
  eq([...fold('Mình đã thử và mình thấy ổn. Mình sẽ giải thích.').matchAll(FIRST_PERSON_VI)].length, 2, 'first person markers (sẽ is narration)')
  eq(PERF.test(fold('Handles 12,000 req/s with p95 40 ms')), true, 'perf figure')
  eq(PERF.test(fold('Throughput thì chưa có số đo')), false, 'the topic word alone is not a perf figure')
  const am = alnumMap(plain('| Ghi chú | 4 MiB |'))
  eq(am.a, 'ghichú4mib', 'alnum form ignores pipes and spaces')
  eq(HEDGE.test(fold('chưa bắt đầu')), true, 'chưa is a hedge')
  eq(HEDGE.test(fold('dự kiến sẽ hỗ trợ')), true, 'hedge')
  eq(HEDGE.test(fold('hệ thống chạy ổn định')), false, 'no hedge')
  const bl = loadBlocklists({ list: () => [] }, ['Acme Corp'])
  eq(scanLeaks(['Cong ty ACME corp là'], bl).errors.length, 1, 'deny term, accent and case insensitive')
  eq(scanLeaks(['acmecorporation'], bl).errors.length, 0, 'deny term respects word boundaries')
  const a = parseArticle('---\ntitle: A: b\nslug: a\n- item\n---\n\nBody')
  eq([a.keys.title, a.errors.length, a.bodyStart], ['A: b', 1, 6], 'front matter cut')
  console.log(JSON.stringify({ selfTest: fails.length ? 'fail' : 'pass', failures: fails }, null, 2))
  return fails.length ? 1 : 0
}

// ---------------------------------------------------------------- cli
function print(res) {
  const order = ['G0', 'G2', 'G3', 'G5', 'G7', 'G8', 'G9']
  for (const g of order) {
    const fs = res.findings.filter((f) => f.gate === g)
    const e = fs.filter((f) => f.level === 'error').length, w = fs.filter((f) => f.level === 'warn').length
    console.log(`\n${g}  ${e ? 'FAIL' : 'no script error'}  (${e} error, ${w} warning, ${fs.length - e - w} info)`)
    for (const f of fs) console.log(`  ${f.level.toUpperCase().padEnd(5)} ${f.code}${f.line ? ` line ${f.line}` : ''}: ${f.msg}`)
  }
  const s = res.stats
  console.log(`\nstats: ${s.words ?? 0} words, ${s.headings ?? 0} headings, blocks ${JSON.stringify(s.blocks ?? {})}, ${s.images ?? 0} image refs, claims ${s.claims ?? 0} ${JSON.stringify(s.byStatus ?? {})}`)
  if (s.claimsToConfirm?.length) console.log('claims to confirm:\n  - ' + s.claimsToConfirm.join('\n  - '))
  console.log(`\nresult: ${res.ok ? 'OK (no script error; the judgment gates are still yours)' : 'ERRORS'}`)
}

if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) {
  const args = process.argv.slice(2)
  if (args.includes('--self-test')) process.exitCode = await selfTest()
  else {
    const val = (n) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : undefined }
    const target = args.find((a, i) => !a.startsWith('--') && !(i > 0 && ['--repo', '--blog', '--taxonomy', '--siblings', '--deny'].includes(args[i - 1])))
    if (!target) { console.error('usage: node check.mjs <article folder|article.md> [--repo <project root of the claim sources>] [--blog <blog repo, default BLOG_REPO>] [--taxonomy f.json] [--siblings a,b] [--deny t1,t2 (third-party names only)] [--no-blocks] [--json] | --self-test'); process.exitCode = 2 }
    else {
      const res = await check(target, { repo: val('repo'), blog: val('blog'), taxonomy: val('taxonomy'), siblings: val('siblings')?.split(','), deny: val('deny')?.split(',').filter(Boolean), noBlocks: args.includes('--no-blocks') })
      if (args.includes('--json')) console.log(JSON.stringify(res, null, 2)); else print(res)
      process.exitCode = res.ok ? 0 : 1
    }
  }
}
