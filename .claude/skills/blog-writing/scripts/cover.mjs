// Renders a cover image for an article with headless Chrome (CDP over a WebSocket, no packages).
//   node cover.mjs <article folder> [--title T] [--kicker K] [--subtitle S] [--html custom.html] [--out assets/cover.png] [--wait ms]
// Default content comes from article.md (title, category as the kicker). Without --html the page is built from templates/cover.html with a
// motif seeded by the slug. Canvas 1280x672 CSS px at 2x = 2560x1344 (the hero ratio); the site shrinks the long edge to 2400.
// Prints one JSON line {"file","width","height","bytes","format"} and the front matter lines to add. Exit 3 when Chrome is missing (skip the cover).
import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync, unlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { SKILL_DIR, imageInfo, parseArticle, slugify } from './lib.mjs'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const args = process.argv.slice(2)
const opt = (name) => { const i = args.indexOf(`--${name}`); return i >= 0 ? args[i + 1] : undefined }
const folder = args.find((a, i) => !a.startsWith('--') && !(i > 0 && args[i - 1].startsWith('--')))
if (!folder) { console.error('usage: node cover.mjs <article folder> [--title T] [--kicker K] [--subtitle S] [--html file] [--out file] [--wait ms]'); process.exit(2) }

const CSS_W = 1280, CSS_H = 672, SCALE = 2, LIMIT = 3.5 * 1024 * 1024
const dir = resolve(folder)
const article = existsSync(join(dir, 'article.md')) ? parseArticle(readFileSync(join(dir, 'article.md'), 'utf8')) : { keys: {} }
const title = opt('title') ?? article.keys.title ?? 'Untitled'
const kicker = opt('kicker') ?? article.keys.category ?? ''
const subtitle = opt('subtitle') ?? ''
const lang = article.keys.language ?? 'vi'
const seed = slugify(article.keys.slug || title)
let output = resolve(dir, opt('out') ?? 'assets/cover.png')

const chromePath = [process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, 'Google/Chrome/Application/chrome.exe'),
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].filter(Boolean).find(existsSync)
if (!chromePath) { console.error('Chrome not found (set CHROME_PATH): skip the cover and leave the cover line out'); process.exit(3) }

function hashSeed(s) { let h = 2166136261; for (const c of s) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619) } return h >>> 0 }
function rng(seedNumber) { let a = seedNumber; return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296 } }
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

function buildHtml() {
  const h = hashSeed(seed), rand = rng(h), hue = h % 360, hue2 = (hue + 28 + Math.floor(rand() * 30)) % 360
  let motif = ''
  const cx = 930 + rand() * 200, cy = 200 + rand() * 280
  for (let i = 0; i < 7; i++) motif += `<circle cx="${cx.toFixed(0)}" cy="${cy.toFixed(0)}" r="${60 + i * 62}" fill="none" stroke="hsl(${hue} 80% 70%)" stroke-opacity="${(0.34 - i * 0.04).toFixed(2)}" stroke-width="${i % 2 ? 1.5 : 3}"/>`
  for (let i = 0; i < 26; i++) { const a = rand() * Math.PI * 2, r = 80 + rand() * 330; motif += `<circle cx="${(cx + Math.cos(a) * r).toFixed(0)}" cy="${(cy + Math.sin(a) * r).toFixed(0)}" r="${(2 + rand() * 5).toFixed(1)}" fill="hsl(${hue2} 90% 75%)" fill-opacity="${(0.25 + rand() * 0.4).toFixed(2)}"/>` }
  for (let i = 0; i < 5; i++) { const y = 80 + rand() * 520; motif += `<line x1="${(700 + rand() * 200).toFixed(0)}" y1="${y.toFixed(0)}" x2="1280" y2="${(y + (rand() - 0.5) * 160).toFixed(0)}" stroke="hsl(${hue} 70% 65%)" stroke-opacity="0.12" stroke-width="2"/>` }
  const n = [...title].length
  const size = n <= 30 ? 76 : n <= 48 ? 64 : n <= 70 ? 54 : 46
  return readFileSync(join(SKILL_DIR, 'templates', 'cover.html'), 'utf8')
    .replace('{{LANG}}', esc(lang)).replace(/\{\{HUE\}\}/g, String(hue)).replace('{{HUE2}}', String(hue2)).replace('{{TITLE_SIZE}}', String(size))
    .replace('{{MOTIF}}', motif).replace('{{KICKER}}', esc(kicker)).replace('{{TITLE}}', esc(title)).replace('{{SUBTITLE}}', esc(subtitle))
}

const profile = mkdtempSync(join(tmpdir(), 'cover-'))
let input = opt('html') ? resolve(opt('html')) : join(profile, 'cover.html')
if (!opt('html')) writeFileSync(input, buildHtml())
else if (!existsSync(input)) { console.error('html not found: ' + input); process.exit(2) }

const port = 9500 + Math.floor(Math.random() * 400)
const proc = spawn(chromePath, ['--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, '--no-first-run', '--disable-gpu', '--hide-scrollbars', '--force-color-profile=srgb', 'about:blank'], { stdio: 'ignore' })
let ws
try {
  let info
  for (let i = 0; i < 80 && !info; i++) { try { info = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json() } catch { await sleep(250) } }
  if (!info) throw new Error('Chrome did not start')
  ws = new WebSocket(info.webSocketDebuggerUrl)
  await new Promise((r, j) => { ws.addEventListener('open', r); ws.addEventListener('error', () => j(new Error('websocket error'))) })
  let id = 0
  const pending = new Map()
  ws.addEventListener('message', (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } })
  const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, (m) => (m.error ? rej(new Error(method + ': ' + m.error.message)) : res(m.result))); ws.send(JSON.stringify({ id: i, method, params })) })
  const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error((r.exceptionDetails.exception?.description || r.exceptionDetails.text).slice(0, 300)); return r.result.value }
  await send('Page.enable'); await send('Runtime.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: CSS_W, height: CSS_H, deviceScaleFactor: SCALE, mobile: false })
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] })
  await send('Page.navigate', { url: pathToFileURL(input).href })
  for (let i = 0; i < 120; i++) { if ((await ev('document.readyState')) === 'complete') break; await sleep(250) }
  await ev('document.fonts ? document.fonts.ready.then(() => true) : true')
  await sleep(400 + Number(opt('wait') ?? 0))
  const shoot = async (format) => Buffer.from((await send('Page.captureScreenshot', { format, clip: { x: 0, y: 0, width: CSS_W, height: CSS_H, scale: 1 }, captureBeyondViewport: false, ...(format === 'jpeg' ? { quality: 92 } : {}) })).data, 'base64')
  let format = /\.jpe?g$/i.test(output) ? 'jpeg' : 'png'
  let buf = await shoot(format)
  if (format === 'png' && buf.length > LIMIT) { format = 'jpeg'; buf = await shoot('jpeg'); try { if (existsSync(output)) unlinkSync(output) } catch {}; output = output.replace(/\.png$/i, '') + '.jpg' }
  mkdirSync(dirname(output), { recursive: true })
  writeFileSync(output, buf)
  const d = imageInfo(buf) ?? { width: 0, height: 0 }
  const rel = output.slice(dir.length + 1).replace(/\\/g, '/')
  console.log(JSON.stringify({ file: output.replace(/\\/g, '/'), width: d.width, height: d.height, bytes: statSync(output).size, format }))
  console.log(`front matter: cover: ${rel}   |   cover_alt: <one line saying what the image shows, up to 300 characters>`)
  if (d.width !== CSS_W * SCALE || d.height !== CSS_H * SCALE) throw new Error(`unexpected size ${d.width}x${d.height}`)
} catch (e) {
  console.error('cover failed: ' + e.message)
  process.exitCode = 1
} finally {
  try { ws?.close() } catch {}
  try { spawnSync(process.platform === 'win32' ? 'taskkill' : 'kill', process.platform === 'win32' ? ['/PID', String(proc.pid), '/T', '/F'] : ['-9', String(proc.pid)], { stdio: 'ignore' }) } catch {}
  try { rmSync(profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 300 }) } catch {}
}
