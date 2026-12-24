import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, writeFile, readdir, rm, rename, utimes } from 'node:fs/promises'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { setTimeout as wait } from 'node:timers/promises'
import { PNG } from 'pngjs'
import { withMD } from '../scripts/client.mjs'
import { Bridge } from '../adapters/bridge.mjs'
import { call } from '../apps/mcp/server.mjs'
import { tools, help, validate } from '../core/contracts.mjs'
import { savedOutlines, render } from '../core/outline.mjs'

test('SDK client discovers 18 tools and receives structured help without MD', async () => {
  await withMD(async (client, invoke) => {
    assert.deepEqual(
      (await client.listTools()).tools.map((t) => t.name),
      tools.map((t) => t.name),
    )
    const { topics, editTopics } = await invoke('md_help')
    assert.equal(tools.length, 18)
    assert.equal(topics.length, 18)
    assert.equal(editTopics.length, 21)
    const options = await invoke('md_help', { topic: 'md_export' })
    const animated = await invoke('md_help', { topic: 'md_animation' })
    assert.equal(animated.tool, 'md_animation')
    assert.equal(animated.actions.bind.avatar, 0)
    assert.equal(options.example.maps.length, 6)
    validate('md_export', { expectedRevision: 'a'.repeat(24), ...options.example })
    for (const topic of [...topics, ...editTopics]) {
      const doc = await invoke('md_help', { topic })
      assert.equal(doc.example.op, topic)
      assert.ok(Object.values(doc.fields).every((type) => doc.types[type]))
      validate(doc.tool, { expectedRevision: 'a'.repeat(24), operations: [doc.example] })
    }
  })
})

test('animation contract separates plans, immediate cancellation and frozen exports', () => {
  const expectedRevision = 'a'.repeat(24),
    recordingId = 'b'.repeat(32)
  const plan = (action, opts = {}) => validate('md_animation', { action, expectedRevision, ...opts })
  for (const action of ['cancel', 'progress']) validate('md_animation', { action, recordingId })
  validate('md_animation', { action: 'status' })
  validate('md_assets', { extension: 'mdd' })
  validate('md_assets', { extension: 'pc2' })
  plan('bind', { asset: 'inbox/a.mdd', avatar: 0, referenceObj: 'inbox/a.obj' })
  plan('bind', { asset: 'inbox/a.PC2', avatar: 1, fps: 24, axes: ['X', 'Z', '-Y'], unit: 'cm' })
  plan('range', { playback: [0, 100], simulation: [5, 50] })
  plan('seek', { frame: 0 })
  plan('record', { unifiedUV: true, maps: ['normal'], preRoll: 2 })
  validate('md_export', {
    format: 'animation',
    expectedRevision,
    recordingId,
    allowPartial: true,
    makeBlend: true,
  })
  for (const [action, args] of [
    ['bind', { asset: 'inbox/x.pc2', avatar: 0 }],
    ['bind', { asset: 'inbox/x.mdd', avatar: 0, fps: 30 }],
    ['bind', { asset: 'inbox/x.mdd', avatar: 0, axes: ['X', '-X', 'Z'] }],
    ['bind', { asset: 'inbox/x.mdd', avatar: 0, blender: 'x.exe' }],
    ['bind', { asset: 'inbox/x.abc', avatar: 0 }],
    ['range', {}],
    ['range', { simulation: [2, 1] }],
    ['range', { playback: [1, 3], simulation: [0, 2] }],
    ['seek', { frame: 1.5 }],
    ['seek', { frame: -1 }],
    ['record', { preRoll: -1 }],
    ['record', { maps: ['normal'] }],
    ['record', { unifiedUV: true, textureSize: 200 }],
    ['progress', { recordingId }],
    ['cancel', {}],
  ])
    assert.throws(() => plan(action, args))
  for (const args of [
    { format: 'obj', recordingId },
    { format: 'animation' },
    { format: 'animation', recordingId, unit: 'm' },
    { format: 'animation', recordingId, makeBlend: 'yes' },
  ])
    assert.throws(() => validate('md_export', { expectedRevision, ...args }))
})

test('OBJ, UV and simulation options reject conflicting or malformed inputs before transport', () => {
  const expectedRevision = 'a'.repeat(24)
  const plan = (...operations) => validate('md_plan', { expectedRevision, operations })
  const obj = (opts) => validate('md_export', { expectedRevision, format: 'obj', ...opts })
  const avatar = { op: 'avatar.import', asset: 'inbox/body.OBJ' }
  const fit = { op: 'uv.layout', mode: 'fit' }
  const sim = { op: 'simulate', steps: 3 }
  plan({ ...avatar, unit: 'cm', axes: ['X', 'Z', '-Y'], translationMm: [0, 0, 50] })
  plan({ ...avatar, asset: 'inbox/body.avt' })
  plan({ ...sim, stepMode: 'batch', stretchLimit: 1.08 })
  plan(fit)
  obj({ unifiedUV: true, createUnifiedTexture: false })
  obj({
    unifiedUV: true,
    textureSize: 1024,
    maps: ['normal', 'diffuse'],
    relativeMargin: false,
    bakeMargin: 4,
  })
  obj({ includeAvatar: true, includeGarment: false, unit: 'm' })
  validate('md_assets', { extension: 'obj' })
  for (const bad of [
    { unit: 'mm', scale: 0.01 },
    { axes: ['X', '-X', 'Z'] },
    { axes: ['x', 'y', 'z'] },
    { axes: ['Y', 'Z'] },
    { asset: 'inbox/body.avt', scale: 1 },
    { asset: 'inbox/body.zpac' },
    { translationMm: [3, 5] },
    { translationMm: [1, 2, Infinity] },
    { autoTranslate: 0 },
    { bAdd: false },
    { ImportObjectType: 1 },
  ])
    assert.throws(() => plan({ ...avatar, ...bad }))
  for (const bad of [
    { ...sim, steps: 301 },
    { ...sim, steps: 1.5 },
    { ...sim, stretchLimit: 0.9 },
    { ...sim, stepMode: 'blind' },
    { ...fit, mode: 'reset' },
    { ...fit, margin: 0.27 },
    { ...fit, margin: false },
  ])
    assert.throws(() => plan(bad))
  assert.throws(() => plan(fit, sim))
  assert.throws(() => plan(avatar, sim))
  for (const args of [
    { format: 'fbx', unit: 'cm' },
    { format: 'glb', packageZip: true },
    { axes: ['X', 'Z', '-X'] },
    { unit: 'mm', scale: 1 },
    { includeGarment: false },
    { maps: ['diffuse'] },
    { createUnifiedTexture: true },
    { unifiedUV: true, textureSize: 513 },
    { unifiedUV: true, bakeMargin: 10 },
    { unifiedUV: true, textureSize: 128, fillSeamSize: 88 },
    { unifiedUV: true, maps: ['bad'] },
    { unifiedUV: true, maps: ['normal', 'normal'] },
    { unifiedUV: true, maps: ['opacity'], createUnifiedTexture: false },
  ])
    assert.throws(() => obj(args))
})

test('fine edit contract rejects malformed selectors, transforms and injected steps', () => {
  const rev = '0'.repeat(24)
  for (const op of [
    { op: 'vertex.move', pattern: 0, vertex: -1, dx: 1 },
    { op: 'curve.set', pattern: 0, edge: 0, controls: [[0, NaN]] },
    { op: 'pattern.transform', patterns: [0], scaleX: 0 },
    { op: 'seam.reverse', seam: 0, side: 'all' },
    { op: 'internal.move', pattern: 0, internal: 0, dx: 1, code: 'foo' },
    { op: 'edit.delete', pattern: 0 },
  ])
    assert.throws(() => validate('md_edit', { expectedRevision: rev, operations: [op] }))
  validate('md_topology', { section: 'internals', pattern: { name: 'A' } })
})

test('fine edit plan contains a layered PNG with seam and internal overlays', async () => {
  const shape = {
    index: 0,
    name: 'piece',
    points: [
      [0, 0],
      [0, 10],
      [10, 10],
      [10, 0],
    ],
    internals: [
      {
        closed: false,
        points: [
          [1, 1],
          [1, 8],
        ],
      },
    ],
  }
  const preview = {
    before: [shape],
    after: [
      {
        ...shape,
        points: [
          [0, 0],
          [0, 10],
          [5, 12, 2],
          [10, 10],
          [10, 0],
        ],
      },
    ],
  }
  const bridge = {
    call: async () => ({
      status: 'ok',
      applied: false,
      preview,
      seamsAfter: [
        [
          [0, 0, true],
          [0, 2, false],
        ],
      ],
    }),
  }
  const r = await call(bridge, 'md_edit', {
    expectedRevision: 'a'.repeat(24),
    operations: [help('curve.set').example],
  })
  assert.equal(r.structuredContent.applied, false)
  assert.equal(r.structuredContent.preview, undefined)
  assert.match(r.structuredContent.diagram.source, /Spline/)
  const img = PNG.sync.read(Buffer.from(r.content[1].data, 'base64'))
  for (const color of ['d2773aff', '8537aeff', '008567ff'])
    assert(img.data.includes(Buffer.from(color, 'hex')))
})

test('MCP rejects invalid input before transport', async () => {
  let count = 0
  const bridge = {
    call: () => {
      count++
    },
  }
  for (const [name, args] of [
    ['md_exec', { code: 'anything' }],
    ['md_apply', { planId: '../bad' }],
    ['md_verify', {}],
    ['md_view', { exportId: 'a'.repeat(32) }],
    ['md_checkpoint', { action: 'create' }],
    ['md_export', { expectedRevision: 'a'.repeat(24), format: 'zprj', path: 'X' }],
    ['md_plan', { expectedRevision: 'a'.repeat(24), operations: [{ op: '__proto__' }] }],
  ])
    assert.ok((await call(bridge, name, args)).isError)
  assert.equal(count, 0)
})

test('v0.2 uses strict selectors, dimensions and document plans', () => {
  const target = { name: 'Front' }
  const rev = 'a'.repeat(24)
  const group = { pattern: target, edges: [1, 3] }
  for (const [name, args] of [
    ['md_document', { action: 'new', expectedRevision: rev }],
    ['md_inspect', { section: 'selection', fabric: { name: 'A' } }],
    ['md_inspect', { section: 'geometry', pattern: 'p_' + rev }],
    ['md_topology', { section: 'seams', pattern: { nativeId: 1418 } }],
    ['md_measure', { kind: 'distance', points: [[1, 3], { pattern: target, point: 2 }] }],
    ['md_measure', { kind: 'compare', a: group, b: group, toleranceMm: 0 }],
    ['md_verify', { expect: { patterns: [{ target, fields: { position: [3, 2] } }] } }],
    ['md_diff', { fromId: 'f'.repeat(32), areaToleranceMm2: 0.1 }],
  ])
    assert.doesNotThrow(() => validate(name, args))
  for (const [name, args] of [
    ['md_inspect', { pattern: { name: 'A', index: 0 } }],
    ['md_inspect', { section: 'avatars', pattern: 0 }],
    ['md_document', { action: 'saveAs', name: 'x' }],
    ['md_document', { action: 'new', expectedRevision: rev, name: 'x' }],
    ['md_document', { action: 'restore', expectedRevision: rev }],
    [
      'md_measure',
      {
        kind: 'angle',
        points: [
          [0, 0],
          [1, 0],
        ],
      },
    ],
    ['md_measure', { kind: 'edges', pattern: 0, edges: [1, 1] }],
    [
      'md_measure',
      {
        kind: 'distance',
        points: [
          [0, 0],
          [1, 0],
        ],
        pattern: 1,
      },
    ],
    ['md_diagnose', { toleranceMm: -1 }],
    ['md_checkpoint', { action: 'list', label: 'unexpected' }],
    ['md_verify', { expect: { patterns: [{ target, fields: { nonsense: true } }] } }],
  ])
    assert.throws(() => validate(name, args))
})

test('plan returns a PNG, not a simulated MD result', async () => {
  const operations = [help('pattern.create').example]
  const bridge = { call: async () => ({ status: 'ok', applied: false, operations }) }
  const r = await call(bridge, 'md_plan', { expectedRevision: 'b'.repeat(24), operations })
  assert.equal(r.structuredContent.applied, false)
  assert.equal(r.content[1].mimeType, 'image/png')
  const img = PNG.sync.read(Buffer.from(r.content[1].data, 'base64'))
  assert.equal(img.width, 1000)
  assert.equal(img.height, 760)
})

test('native JSON converts spline spans to drawing points', () => {
  const line = (pts) => ({ PointList: pts.map(([x, y]) => ({ Position: { x, y } })) })
  const shape = {
    FabricList: [],
    PatternList: [
      {
        Name: 'A',
        ShapeInfo: {
          LineList: [
            line([
              [0, 0],
              [1, 1],
              [2, 0],
            ]),
            line([
              [2, 0],
              [0, -2],
            ]),
            line([
              [0, -2],
              [0, 0],
            ]),
          ],
        },
      },
    ],
  }
  const sketch = savedOutlines(shape)
  assert.ok(sketch.outlines[0].points.length > 3)
  assert.equal(render(sketch).metadata.legend[0].name, 'A')
})

async function fakeSession(t, timeout = 600) {
  const root = await mkdtemp(join(tmpdir(), 'md-atelier-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  const sessionId = 'a'.repeat(32),
    base = join(root, 'sessions', sessionId)
  const queue = join(base, 'queue'),
    jobs = join(base, 'jobs')
  await mkdir(queue, { recursive: true })
  await mkdir(jobs)
  await writeFile(join(root, 'active.json'), JSON.stringify({ sessionId, protocol: 1 }))
  await writeFile(join(base, 'alive'), '')
  return { queue, jobs, base, sessionId, bridge: new Bridge(root, timeout) }
}

test('expired sessions never receive writes', async (t) => {
  const { bridge, queue, base } = await fakeSession(t)
  await utimes(join(base, 'alive'), new Date(0), new Date(0))
  assert.equal((await bridge.call('md_capabilities')).connected, false)
  assert.equal((await bridge.call('md_apply')).status, 'error')
  assert.deepEqual(await readdir(queue), [])
})

test('unclaimed timed out request is retracted', async (t) => {
  const { bridge, queue } = await fakeSession(t, 40)
  const r = await bridge.call('md_apply')
  assert.equal(r.status, 'error')
  assert.deepEqual(await readdir(queue), [])
})

test('timeout after claim gives a queryable job without a second write', async (t) => {
  const { bridge, queue, jobs, sessionId } = await fakeSession(t, 300)
  const pending = bridge.call('md_apply')
  let file
  for (let i = 0; i < 40 && !file; i++) {
    file = (await readdir(queue)).find((n) => n.endsWith('.ready'))
    if (!file) await wait(5)
  }
  assert.ok(file)
  const jobId = file.split('.')[0]
  await rename(join(queue, file), join(queue, jobId + '.running'))
  const state = await pending
  assert.equal(state.status, 'running')
  assert.equal(state.jobId, jobId)
  const result = { jobId, sessionId, status: 'ok', patternCount: 2 }
  await writeFile(join(jobs, jobId + '.json'), JSON.stringify(result))
  assert.deepEqual(await bridge.call('md_job', { sessionId, jobId }), result)
  assert.equal((await readdir(queue)).length, 1)
})
