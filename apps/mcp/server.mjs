import { Server } from '@modelcontextprotocol/sdk/server/index.js'
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js'
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js'
import { readFile, realpath, stat } from 'node:fs/promises'
import { join } from 'node:path'
import { createHash } from 'node:crypto'
import { tools, validate, help } from '../../core/contracts.mjs'
import { render, savedOutlines, plannedOutlines, editPreview } from '../../core/outline.mjs'
import { Bridge, runtime } from '../../adapters/bridge.mjs'

async function savedView(bridge, exportId, signal) {
  const result = await bridge.call('md_verify', { category: 'exports', id: exportId }, signal)
  if (result.status !== 'ok') return result
  const a = result.artifact
  if (!result.verified || a.format !== 'json' || a.id !== exportId)
    throw Error('Expected a verified MD pattern JSON export')
  const file = join(runtime, 'exports', exportId, 'garment.json')
  if ((await realpath(file)) !== file || (await stat(file)).size > 16 * 1024 * 1024)
    throw Error('Invalid or oversized JSON export')
  const bytes = await readFile(file)
  if (createHash('sha256').update(bytes).digest('hex') !== a.sha256) throw Error('Export changed')
  return {
    status: 'ok',
    source: 'Saved MD pattern JSON, spline approximation',
    exportId,
    sourceRevision: a.sourceRevision,
    ...savedOutlines(JSON.parse(bytes.toString('utf8'))),
  }
}

async function preview(result) {
  if (result.outlines) {
    const { bytes, metadata } = render(result)
    delete result.outlines
    result.diagram = metadata
    return bytes
  }
  const id = result.image.id
  if (!/^[a-f0-9]{32}$/.test(id)) throw Error('Invalid view ID')
  const file = join(runtime, 'views', id, 'garment.png')
  if ((await realpath(file)) !== file || (await stat(file)).size > 12 * 1024 * 1024)
    throw Error('Invalid view file or over 12 MiB')
  const bytes = await readFile(file)
  if (
    createHash('sha256').update(bytes).digest('hex') !== result.image.sha256 ||
    !bytes.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex'))
  )
    throw Error('Invalid PNG from MD')
  return bytes
}

export async function call(bridge, name, args = {}, signal) {
  let data, bytes
  try {
    validate(name, args)
    if (name === 'md_help') data = { status: 'ok', ...help(args.topic) }
    else if (name === 'md_view' && args.exportId) data = await savedView(bridge, args.exportId, signal)
    else data = await bridge.call(name, args, signal)
    if (data.status === 'ok' && (data.image || data.outlines)) bytes = await preview(data)
    if (name === 'md_edit' && data.status === 'ok' && data.preview) {
      const drawing = editPreview(data.preview, data.seamsBefore, data.seamsAfter)
      bytes = drawing.bytes
      data.diagram = drawing.metadata
      delete data.preview
    }
    if (
      name === 'md_plan' &&
      data.status === 'ok' &&
      data.operations.some((op) => op.op === 'pattern.create')
    ) {
      const drawing = render(plannedOutlines(data.operations))
      bytes = drawing.bytes
      data.diagram = {
        ...drawing.metadata,
        source: 'Proposed new pieces only, before later operations. Spline approximation.',
      }
    }
  } catch (err) {
    data = { status: 'error', message: err.message }
  }
  const content = [{ type: 'text', text: JSON.stringify(data) }]
  if (bytes) content.push({ type: 'image', mimeType: 'image/png', data: bytes.toString('base64') })
  return { content, structuredContent: data, isError: data.status === 'error' }
}

export async function serve() {
  const bridge = new Bridge()
  const server = new Server({ name: 'md-atelier', version: '0.3.0' }, { capabilities: { tools: {} } })
  server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools }))
  server.setRequestHandler(CallToolRequestSchema, ({ params }, extra) =>
    call(bridge, params.name, params.arguments, extra.signal),
  )
  await server.connect(new StdioServerTransport())
}
