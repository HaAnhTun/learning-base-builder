// Copies tests/trap-repo to <target> and makes three commits with a neutral author, so the copy has a real git history.
//   node tests/setup-trap.mjs <target dir>
import { cpSync, existsSync, mkdirSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

const target = process.argv[2]
if (!target) { console.error('usage: node tests/setup-trap.mjs <target dir>'); process.exit(2) }
const src = join(dirname(fileURLToPath(import.meta.url)), 'trap-repo')
const dest = resolve(target)
if (existsSync(join(dest, '.git'))) { console.error('target already has a git repository'); process.exit(2) }
mkdirSync(dest, { recursive: true })
cpSync(src, dest, { recursive: true })
const git = (...a) => {
  const r = spawnSync('git', ['-C', dest, '-c', 'user.name=Test Author', '-c', 'user.email=test.author@example.com', ...a], { encoding: 'utf8' })
  if (r.status !== 0) throw new Error(r.stderr)
}
git('init', '-q')
git('add', 'package.json', 'src', 'test')
git('commit', '-q', '-m', 'feat: SQS worker with retry and backoff')
git('add', 'Dockerfile', 'infra')
git('commit', '-q', '-m', 'build: Dockerfile and ECS task definition')
git('add', '.')
git('commit', '-q', '-m', 'docs: README and roadmap')
console.log('trap repo ready at ' + dest.split('\\').join('/'))
