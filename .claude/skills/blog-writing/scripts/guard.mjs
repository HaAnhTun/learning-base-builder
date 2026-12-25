// PreToolUse hook of the skill (frontmatter of SKILL.md). Exit 2 blocks: git commit/push in BLOG_REPO, a file-tool write inside BLOG_REPO outside OUT_DIR,
// and an HTTP client command to an import apply or post publish route. Everything else exits 0. It reads the command text only: a shell redirect
// or copy into the repository, or a request sent from inside a script, is not seen.
import { existsSync, readFileSync, realpathSync } from 'node:fs'
import { homedir } from 'node:os'
import { basename, dirname, join, resolve } from 'node:path'
import { loadConfig } from './lib.mjs'

const input = JSON.parse(readFileSync(0, 'utf8'))
const cfg = loadConfig() // a missing config exits 1: a visible non-blocking error, since the blog repository is then unknown

/** Absolute path from base; understands quotes, ~, $HOME and the /d/... form of Git Bash. */
const abs = (base, p) => resolve(base, p.replace(/["']/g, '').replace(/^(~|\$HOME|\$env:USERPROFILE)(?=$|[\\/])/i, () => homedir()).replace(process.platform === 'win32' ? /^\/([a-zA-Z])(\/|$)/ : /(?!)/, '$1:/'))
/** Comparable form: links resolved through the nearest existing folder, forward slashes, lower case on Windows. */
function norm(p) {
  let head = resolve(p)
  const tail = []
  while (!existsSync(head) && dirname(head) !== head) { tail.unshift(basename(head)); head = dirname(head) }
  try { head = realpathSync.native(head) } catch {}
  const s = join(head, ...tail).replace(/\\/g, '/').replace(/\/+$/, '')
  return process.platform === 'win32' ? s.toLowerCase() : s
}
const inside = (p, root) => Boolean(root) && (norm(p) === norm(root) || norm(p).startsWith(norm(root) + '/'))
const block = (why) => { console.error(`blog-writing guard: ${why}. The skill stops at the ZIP and writes only under OUT_DIR.`); process.exit(2) }

const repo = cfg.BLOG_REPO
const cwd = input.cwd ?? process.cwd()
const file = input.tool_input?.file_path ?? input.tool_input?.notebook_path
if (file) {
  const p = abs(cwd, file)
  if (inside(p, repo) && !inside(p, cfg.OUT_DIR)) block(`${input.tool_name} into the blog repository is blocked (${p})`)
}

// Shell commands: split into simple commands, follow cd, and look at the folder each git commit/push runs in.
let dir = cwd
const stack = [] // folders to restore when a subshell or $( ) closes; PowerShell parentheses keep the new location
const text = String(input.tool_input?.command ?? '').replace(/(?<=\s)[\\`]\r?\n/g, ' ') // join continued lines
const tokens = text.match(/(?:"[^"]*"|'[^']*'|[^\s;&|()"'])+|[;&|()\n]/g) ?? []
const commands = [[]]
for (const t of tokens) if (/^[()]$/.test(t)) commands.push([t], []); else if (/^[;&|\n]$/.test(t)) commands.push([]); else commands.at(-1).push(t)
for (const words of commands) {
  if (words[0] === '(') { stack.push(dir); continue }
  if (words[0] === ')') { const back = stack.pop(); if (input.tool_name !== 'PowerShell') dir = back ?? dir; continue }
  while (/^([A-Za-z_]\w*=|\{$)/.test(words[0] ?? '')) words.shift()
  if (words[1] === '=') words.splice(0, 2) // PowerShell: $r = irm ...
  const name = (words[0] ?? '').replace(/["']/g, '').split(/[\\/]/).at(-1).toLowerCase().replace(/\.exe$/, '')
  if (['curl', 'wget', 'irm', 'iwr', 'invoke-restmethod', 'invoke-webrequest', 'http', 'https', 'xh'].includes(name) && words.some((w) => /(post|site)-import\/apply|\/admin\/posts\/[^\s?#]*\/publish(?![\w-])/i.test(w))) block('an import apply or publish call is blocked')
  if (['cd', 'pushd', 'chdir', 'set-location', 'push-location', 'sl'].includes(name)) {
    dir = abs(dir, words.slice(1).find((w) => !w.startsWith('-')) ?? '~')
    continue
  }
  if (name !== 'git') continue
  let i = 1, at = dir
  const others = []
  for (; words[i]?.startsWith('-'); i++) {
    const long = words[i].match(/^--(?:git-dir|work-tree)(?:=(.*))?$/)
    if (words[i] === '-C') at = abs(at, words[++i] ?? '.')
    else if (words[i] === '-c') i++
    else if (long) others.push(abs(at, long[1] ?? words[++i] ?? '.'))
  }
  if (/^(commit|push)$/.test(words[i] ?? '') && [at, ...others].some((p) => inside(p, repo))) block(`git ${words[i]} in the blog repository is blocked`)
}
