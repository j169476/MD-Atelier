import { readFile, rename, stat, unlink, writeFile } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'

export const runtime = fileURLToPath(new URL('../runtime/', import.meta.url))
const id = /^[a-f0-9]{32}$/
const read = async (path) => JSON.parse(await readFile(path, 'utf8'))
const exists = async (path) =>
  stat(path).then(
    () => true,
    () => false,
  )
const interrupted = 'Check md_job with these IDs. Do not repeat a write whose result is unknown.'

export class Bridge {
  constructor(base = runtime, timeout = 18000) {
    this.base = base
    this.timeout = timeout
  }
  async current() {
    const { sessionId, protocol } = await read(join(this.base, 'active.json'))
    if (!id.test(sessionId) || protocol !== 1) throw Error('Unexpected MD bridge protocol')
    const dir = join(this.base, 'sessions', sessionId)
    const alive = await stat(join(dir, 'alive'))
    if (Date.now() - alive.mtimeMs > 8000) throw Error('MD is busy or stopped')
    return { sessionId, dir }
  }
  async job({ sessionId, jobId }) {
    if (!id.test(sessionId) || !id.test(jobId)) throw Error('Invalid job ID')
    const dir = join(this.base, 'sessions', sessionId)
    const result = join(dir, 'jobs', jobId + '.json')
    if (await exists(result)) return read(result)
    const running = await exists(join(dir, 'queue', jobId + '.running'))
    const queued = await exists(join(dir, 'queue', jobId + '.ready'))
    if (await exists(result)) return read(result)
    const active = await this.current().catch(() => null)
    const status =
      active?.sessionId !== sessionId ? 'unknown' : running ? 'running' : queued ? 'queued' : 'unknown'
    return { sessionId, jobId, status, message: interrupted }
  }
  async call(tool, args = {}, signal) {
    if (tool === 'md_job') return this.job(args)
    let active
    try {
      active = await this.current()
    } catch (error) {
      return {
        status: tool === 'md_capabilities' ? 'offline' : 'error',
        connected: false,
        backend: 'marvelous',
        message: 'MD 未响应。如未在运行任务，请在 MD 中点击「脚本 → 插件 → MD_Atelier」。',
        loader: join(this.base, 'MD_Atelier.py'),
        reason: error.code ?? error.message,
      }
    }
    const { dir, sessionId } = active
    const jobId = randomUUID().replaceAll('-', '')
    const start = Date.now()
    const request = JSON.stringify({ tool, args, sessionId, deadline: start + 10000 })
    if (Buffer.byteLength(request) > 262144) throw Error('Request exceeds 256 KiB')
    const queue = join(dir, 'queue', jobId)
    const result = join(dir, 'jobs', jobId + '.json')
    signal?.throwIfAborted()
    await writeFile(queue + '.tmp', request, { flag: 'wx' })
    await rename(queue + '.tmp', queue + '.ready')
    while (!signal?.aborted && Date.now() - start < this.timeout) {
      if (await exists(result)) return read(result)
      await delay(65)
    }
    // If the host won the rename race the task may still finish. Never retry an apply.
    try {
      await unlink(queue + '.ready')
      return { sessionId, jobId, status: 'error', message: 'Cancelled before MD began execution' }
    } catch {
      return this.job({ sessionId, jobId })
    }
  }
}
