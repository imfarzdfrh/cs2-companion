import { spawnSync } from 'node:child_process'
console.warn('DEMO-ONLY Android build. Live account login is disabled in native mode.')
for (const args of [
  ['--filter', '@cs2/mobile', 'build'],
  ['--filter', '@cs2/mobile', 'exec', 'cap', 'sync', 'android'],
]) {
  const result = spawnSync('pnpm', args, { stdio: 'inherit' })
  if (result.status !== 0) process.exit(result.status ?? 1)
}
