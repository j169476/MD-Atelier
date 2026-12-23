import { execFileSync } from 'node:child_process'
import { realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { basename, resolve } from 'node:path'

const main = realpathSync(fileURLToPath(new URL('../apps/mcp/main.mjs', import.meta.url)))
const codex = (args) =>
  execFileSync('codex.exe', ['mcp', ...args], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })
let current
try {
  current = JSON.parse(codex(['get', 'md_atelier', '--json']))
} catch (error) {
  if (!String(error.stderr).includes("No MCP server named 'md_atelier'")) throw error
}
if (current) {
  const { command, args } = current.transport
  if (
    !current.enabled ||
    !command ||
    !['node', 'node.exe'].includes(basename(command).toLowerCase()) ||
    args?.length !== 1 ||
    resolve(args[0]) !== main
  )
    throw Error('A different md_atelier registration exists. Left it unchanged.')
}
console.log(codex(['add', 'md_atelier', '--', process.execPath, main]).trim())
