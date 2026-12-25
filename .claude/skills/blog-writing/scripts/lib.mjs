// Shared helpers of the blog-writing scripts. Node >= 22, built-in modules only.
import { existsSync, readFileSync, readdirSync, statSync, mkdirSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { homedir, tmpdir } from 'node:os'
import { dirname, join, resolve, relative } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { deflateRawSync, inflateRawSync } from 'node:zlib'

export const SKILL_DIR = resolve(dirname(fileURLToPath(import.meta.url)), '..')

// ---------------------------------------------------------------- config (behaviour keys: the Config block of SKILL.md; machine paths: a file outside the skill folder)
export function loadConfig() {
  const cfg = {}
  const read = (file) => readFileSync(file, 'utf8').replace(/\r\n?/g, '\n')
  const block = read(join(SKILL_DIR, 'SKILL.md')).match(/## Config[\s\S]*?```\n([\s\S]*?)```/)
  if (!block) throw new Error('blog-writing: no Config block in SKILL.md')
  const file = process.env.BLOG_WRITING_CONFIG ?? join(homedir(), '.claude', 'blog-writing.config')
  if (!existsSync(file)) throw new Error(`blog-writing: config file not found: ${file} (copy templates/blog-writing.config of the skill there and fill it in)`)
  for (const line of `${block[1]}\n${read(file)}`.split('\n')) {
    const mm = line.match(/^([A-Z_]+)\s*=\s*([^#]*?)\s*(#.*)?$/)
    if (mm) cfg[mm[1]] = mm[2].trim()
  }
  if (process.env.BLOG_API_BASE) cfg.API_BASE = process.env.BLOG_API_BASE
  if (process.env.BLOG_REPO) cfg.BLOG_REPO = process.env.BLOG_REPO
  cfg.list = (key) => (cfg[key] ?? '').split(';').map((s) => s.trim()).filter(Boolean)
  return cfg
}

// ---------------------------------------------------------------- text
export function fold(s) {
  return s.replace(/đ/g, 'd').replace(/Đ/g, 'D').normalize('NFD').replace(/\p{Mn}/gu, '').toLowerCase()
}
export const slugify = (s) => fold(s).replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')

/** The cut the importer makes: returns { keys, firsts, errors, bodyStart, lines }. Keys keep the first value; the value is everything after the first colon. */
export function parseArticle(text) {
  let t = text.replace(/^﻿/, '').replace(/\r\n?/g, '\n')
  const lines = t.split('\n')
  const errors = []
  let i = 0
  while (i < lines.length && lines[i].trim() === '') i++
  if (i >= lines.length || lines[i] !== '---') return { keys: {}, firsts: {}, errors: ['the file must start with front matter between two --- lines'], bodyStart: 0, lines }
  let j = i + 1
  while (j < lines.length && lines[j].trim() !== '---') j++
  if (j >= lines.length) return { keys: {}, firsts: {}, errors: ['the front matter is not closed with ---'], bodyStart: 0, lines }
  const keys = {}
  const firsts = {}
  for (let k = i + 1; k < j; k++) {
    const line = lines[k]
    const s = line.trim()
    if (s === '' || s.startsWith('#')) continue
    const m = line.match(/^([^:\s][^:]*):(.*)$/)
    if (!m) {
      errors.push(`line ${k + 1}: front matter lines must be key: value`)
      continue
    }
    const key = m[1]
    if (key in keys) {
      errors.push(`line ${k + 1}: the key ${key} is given twice; first at line ${firsts[key]}`)
      continue
    }
    keys[key] = m[2].trim()
    firsts[key] = k + 1
  }
  let b = j + 1
  while (b < lines.length && lines[b].trim() === '') b++
  return { keys, firsts, errors, bodyStart: b, lines }
}

// ---------------------------------------------------------------- images
/** Magic-byte detection like the importer: { format: 'png'|'jpeg'|'webp', width, height } or null. */
export function imageInfo(buf) {
  if (buf.length > 24 && buf.readUInt32BE(0) === 0x89504e47 && buf.toString('latin1', 12, 16) === 'IHDR') {
    return { format: 'png', width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) }
  }
  if (buf.length > 4 && buf[0] === 0xff && buf[1] === 0xd8) {
    let o = 2
    while (o + 9 < buf.length) {
      if (buf[o] !== 0xff) { o++; continue }
      const m = buf[o + 1]
      if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) return { format: 'jpeg', height: buf.readUInt16BE(o + 5), width: buf.readUInt16BE(o + 7) }
      o += 2 + buf.readUInt16BE(o + 2)
    }
    return { format: 'jpeg', width: 0, height: 0 }
  }
  if (buf.length > 30 && buf.toString('latin1', 0, 4) === 'RIFF' && buf.toString('latin1', 8, 12) === 'WEBP') {
    const kind = buf.toString('latin1', 12, 16)
    if (kind === 'VP8X') return { format: 'webp', width: 1 + buf.readUIntLE(24, 3), height: 1 + buf.readUIntLE(27, 3) }
    if (kind === 'VP8 ') return { format: 'webp', width: buf.readUInt16LE(26) & 0x3fff, height: buf.readUInt16LE(28) & 0x3fff }
    if (kind === 'VP8L') {
      const b = buf.readUInt32LE(21)
      return { format: 'webp', width: (b & 0x3fff) + 1, height: ((b >> 14) & 0x3fff) + 1 }
    }
    return { format: 'webp', width: 0, height: 0 }
  }
  return null
}

// ---------------------------------------------------------------- zip
let CRC_TABLE
export function crc32(buf) {
  if (!CRC_TABLE) {
    CRC_TABLE = new Uint32Array(256)
    for (let n = 0; n < 256; n++) {
      let c = n
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
      CRC_TABLE[n] = c >>> 0
    }
  }
  let c = 0xffffffff
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

/** Deterministic ZIP: regular files only, UTF-8 names, fixed 1980-01-01 stamp, deflate only when it shrinks. files: [{ name, data }] in the order to write. */
export function zipFiles(files) {
  const locals = []
  const centrals = []
  let offset = 0
  for (const { name, data } of files) {
    const nameBytes = Buffer.from(name, 'utf8')
    const deflated = deflateRawSync(data, { level: 9 })
    const useDeflate = deflated.length < data.length
    const body = useDeflate ? deflated : data
    const crc = crc32(data)
    const local = Buffer.alloc(30)
    local.writeUInt32LE(0x04034b50, 0)
    local.writeUInt16LE(20, 4)
    local.writeUInt16LE(0x0800, 6)
    local.writeUInt16LE(useDeflate ? 8 : 0, 8)
    local.writeUInt16LE(0, 10)
    local.writeUInt16LE((0 << 9) | (1 << 5) | 1, 12)
    local.writeUInt32LE(crc, 14)
    local.writeUInt32LE(body.length, 18)
    local.writeUInt32LE(data.length, 22)
    local.writeUInt16LE(nameBytes.length, 26)
    locals.push(local, nameBytes, body)
    const central = Buffer.alloc(46)
    central.writeUInt32LE(0x02014b50, 0)
    central.writeUInt16LE((3 << 8) | 20, 4)
    central.writeUInt16LE(20, 6)
    central.writeUInt16LE(0x0800, 8)
    central.writeUInt16LE(useDeflate ? 8 : 0, 10)
    central.writeUInt16LE(0, 12)
    central.writeUInt16LE((0 << 9) | (1 << 5) | 1, 14)
    central.writeUInt32LE(crc, 16)
    central.writeUInt32LE(body.length, 20)
    central.writeUInt32LE(data.length, 24)
    central.writeUInt16LE(nameBytes.length, 28)
    central.writeUInt32LE((0o100644 << 16) >>> 0, 38)
    central.writeUInt32LE(offset, 42)
    centrals.push(central, nameBytes)
    offset += local.length + nameBytes.length + body.length
  }
  const directory = Buffer.concat(centrals)
  const end = Buffer.alloc(22)
  end.writeUInt32LE(0x06054b50, 0)
  end.writeUInt16LE(files.length, 8)
  end.writeUInt16LE(files.length, 10)
  end.writeUInt32LE(directory.length, 12)
  end.writeUInt32LE(offset, 16)
  return Buffer.concat([...locals, directory, end])
}

/** Reads the central directory: [{ name, isDir, size, method, flags, data }]; throws on a damaged archive. */
export function readZip(buf) {
  let e = -1
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) { e = i; break }
  }
  if (e < 0) throw new Error('no end-of-central-directory record: not a ZIP file')
  const count = buf.readUInt16LE(e + 10)
  let p = buf.readUInt32LE(e + 16)
  const out = []
  for (let n = 0; n < count; n++) {
    if (buf.readUInt32LE(p) !== 0x02014b50) throw new Error('damaged central directory')
    const flags = buf.readUInt16LE(p + 8)
    const method = buf.readUInt16LE(p + 10)
    const csize = buf.readUInt32LE(p + 20)
    const size = buf.readUInt32LE(p + 24)
    const nlen = buf.readUInt16LE(p + 28)
    const xlen = buf.readUInt16LE(p + 30)
    const clen = buf.readUInt16LE(p + 32)
    const lho = buf.readUInt32LE(p + 42)
    const name = buf.toString('utf8', p + 46, p + 46 + nlen)
    const dataAt = lho + 30 + buf.readUInt16LE(lho + 26) + buf.readUInt16LE(lho + 28)
    const raw = buf.subarray(dataAt, dataAt + csize)
    out.push({
      name, isDir: name.endsWith('/'), size, method, flags,
      data: () => (method === 0 ? Buffer.from(raw) : method === 8 ? inflateRawSync(raw) : (() => { throw new Error(`unsupported compression method ${method}`) })()),
    })
    p += 46 + nlen + xlen + clen
  }
  return out
}

// ---------------------------------------------------------------- repo helpers
/** The frontend folder that has the toolchain (rolldown): BLOG_REPO\frontend first, then the worktrees. */
export function findFrontend(repo) {
  const cands = [join(repo, 'frontend')]
  const wt = join(repo, '.worktrees')
  if (existsSync(wt)) for (const d of readdirSync(wt)) cands.push(join(wt, d, 'frontend'))
  return cands.find((c) => existsSync(join(c, 'node_modules', 'rolldown', 'dist', 'index.mjs')) && existsSync(join(c, 'lib', 'blocks', 'validate.ts'))) ?? null
}

/** Builds (or reuses) a bundle of the repository's block validator and returns { validateBlocks, countBlocks, source }. null when no toolchain is found. */
export async function loadValidator(repo) {
  const frontend = findFrontend(repo)
  if (!frontend) return null
  const blocks = join(frontend, 'lib', 'blocks')
  const h = createHash('sha1')
  for (const f of readdirSync(blocks).filter((n) => n.endsWith('.ts') && !/\.test\./.test(n)).sort()) {
    const st = statSync(join(blocks, f))
    h.update(`${f}:${st.size}:${Math.floor(st.mtimeMs)};`)
  }
  const cache = join(tmpdir(), 'blog-writing-cache')
  mkdirSync(cache, { recursive: true })
  const out = join(cache, `validate-${h.digest('hex').slice(0, 12)}.mjs`)
  if (!existsSync(out)) {
    const entry = join(cache, 'entry.ts')
    const toImport = (p) => JSON.stringify(p.replace(/\\/g, '/'))
    writeFileSync(entry, `export { validateBlocks } from ${toImport(join(blocks, 'validate.ts'))}\nexport { countBlocks } from ${toImport(join(blocks, 'summary.ts'))}\n`)
    const { rolldown } = await import(pathToFileURL(join(frontend, 'node_modules', 'rolldown', 'dist', 'index.mjs')).href)
    const rawTs = readFileSync(join(frontend, 'tsconfig.json'), 'utf8')
    let tsconfig
    try { tsconfig = JSON.parse(rawTs) } catch { tsconfig = JSON.parse(rawTs.replace(/^\s*\/\/.*$/gm, '').replace(/,(\s*[}\]])/g, '$1')) }
    const alias = {}
    for (const [k, v] of Object.entries(tsconfig.compilerOptions?.paths ?? {})) alias[k.replace(/\/\*$/, '')] = join(frontend, v[0].replace(/\/\*$/, '').replace(/^\.\//, ''))
    const bundle = await rolldown({ input: entry, platform: 'node', cwd: frontend, resolve: { alias }, treeshake: true, logLevel: 'warn' })
    await bundle.write({ file: out, format: 'esm', sourcemap: false })
    await bundle.close()
  }
  const mod = await import(pathToFileURL(out).href)
  return { validateBlocks: mod.validateBlocks, countBlocks: mod.countBlocks, source: relative(repo, frontend) || frontend }
}

export function walkFiles(dir, prefix = '') {
  const res = []
  if (!existsSync(dir)) return res
  for (const entry of readdirSync(dir).sort()) {
    const p = join(dir, entry)
    if (statSync(p).isDirectory()) res.push(...walkFiles(p, `${prefix}${entry}/`))
    else res.push({ name: `${prefix}${entry}`, path: p })
  }
  return res
}
