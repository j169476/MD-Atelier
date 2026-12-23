import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { fileURLToPath } from 'node:url'

export async function withMD(fn, transport) {
  const client = new Client({ name: 'md-atelier-check', version: '0.3.0' })
  const args = [fileURLToPath(new URL('../apps/mcp/main.mjs', import.meta.url))]
  await client.connect(new StdioClientTransport(transport ?? { command: process.execPath, args }))
  try {
    return await fn(client, async (name, args = {}) => {
      const result = await client.callTool({ name, arguments: args })
      const data = result.structuredContent
      if (result.isError || !data) throw Error(result.content[0]?.text ?? 'MCP call failed')
      return data
    })
  } finally {
    await client.close()
  }
}
