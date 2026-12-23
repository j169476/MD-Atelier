import { withMD } from './client.mjs'
import { execFileSync } from 'node:child_process'
import { tmpdir } from 'node:os'
import { realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { basename } from 'node:path'

let transport
if (process.argv.includes('--codex')) {
  const cfg = JSON.parse(
    execFileSync('codex.exe', ['mcp', 'get', 'md_atelier', '--json'], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    }),
  )
  const { type, command, args } = cfg.transport
  if (
    !cfg.enabled ||
    type !== 'stdio' ||
    !['node', 'node.exe'].includes(basename(command).toLowerCase()) ||
    args.length !== 1 ||
    realpathSync(args[0]) !== realpathSync(fileURLToPath(new URL('../apps/mcp/main.mjs', import.meta.url)))
  )
    throw Error('Codex md_atelier does not point to this installation')
  transport = { command, args, cwd: tmpdir() }
}
await withMD(async (client, call) => {
  const tools = (await client.listTools()).tools.map((t) => t.name)
  const live = await call('md_capabilities')
  console.log(JSON.stringify({ tools, live }, null, 2))
  if (!live.connected) process.exitCode = 1
}, transport)
