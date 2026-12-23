import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { mkdir, writeFile } from 'node:fs/promises'
import { editPreview } from '../core/outline.mjs'

const plan = JSON.parse(
  execFileSync('python', [fileURLToPath(new URL('./preview-edit.py', import.meta.url))], {
    encoding: 'utf8',
  }),
)
const img = editPreview(plan.preview, plan.seamsBefore, plan.seamsAfter)
const dir = new URL('../output/', import.meta.url)
await mkdir(dir, { recursive: true })
const target = new URL('MD-Atelier-v0.3-preview.png', dir)
await writeFile(target, img.bytes)
console.log(
  JSON.stringify({
    source: plan.source,
    applied: plan.applied,
    changes: plan.changes,
    path: fileURLToPath(target),
  }),
)
