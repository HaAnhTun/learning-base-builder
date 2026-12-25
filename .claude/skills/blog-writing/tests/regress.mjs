// Mechanical regression of the skill's scripts: node tests/regress.mjs
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'
import { check } from '../scripts/check.mjs'
import { loadConfig, readZip, zipFiles } from '../scripts/lib.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const repo = loadConfig().BLOG_REPO
const fails = []

const good = await check(join(root, 'examples', 'good-article'), { repo })
if (!good.ok) fails.push('good-article must pass: ' + good.findings.filter((f) => f.level === 'error').map((f) => f.code).join(', '))

const bad = await check(join(root, 'examples', 'bad-article'), { repo })
const codes = new Set(bad.findings.map((f) => f.code))
for (const c of ['claim-path', 'claim-wording', 'claim-evidence', 'claim-orphan', 'experience-source', 'experience-assumed', 'experience-uncovered',
  'figure-uncovered', 'external-unhedged', 'toi', 'banned-opener', 'series-nav', 'emoji', 'generic-heading', 'banned-closer', 'ignored-key',
  'unknown-key', 'slug-generic', 'h1', 'toc', 'fence-label', 'alt-missing', 'image-missing', 'unsafe-html', 'absolute',
  'banned-phrase', 'title-length', 'excerpt-length', 'tags-count', 'provenance-label', 'claim-status']) {
  if (!codes.has(c)) fails.push(`bad-article must raise ${c}`)
}

const files = [{ name: 'article.md', data: readFileSync(join(root, 'examples', 'good-article', 'article.md')) }, { name: 'assets/a.png', data: Buffer.from('x') }]
const back = readZip(zipFiles(files))
if (back.length !== 2 || back[0].data().toString() !== files[0].data.toString()) fails.push('zip round trip')

console.log(JSON.stringify({ regress: fails.length ? 'fail' : 'pass', failures: fails }, null, 2))
process.exitCode = fails.length ? 1 : 0
