// Opt-in only. Exercises the real registered project through a fresh MCP stdio process.
import { withMD } from './client.mjs'
import assert from 'node:assert/strict'
import { readFile, writeFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { isAbsolute, relative, resolve, sep } from 'node:path'

const file = (p) => fileURLToPath(new URL('../' + p, import.meta.url))
const hash = async (path) =>
  createHash('sha256')
    .update(await readFile(path))
    .digest('hex')
const source = file('inbox/Atlantic.zprj')
const original = await hash(source)
const report = {
  startedUtc: new Date().toISOString(),
  sourceSha256: original,
  passed: [],
  refusals: [],
  jobs: [],
  plans: [],
}
async function pass(check, observed) {
  report.passed.push({ check, observed })
  console.log('PASS', check, JSON.stringify(observed))
  await writeFile(file('runtime/acceptance-v03-progress.json'), JSON.stringify(report, null, 2) + '\n')
}
const A = { name: 'V03_A' },
  B = { name: 'V03_B' }
const panel = (name, x) => ({
  op: 'pattern.create',
  name,
  points: [
    [x, 1200],
    [x + 200, 1200],
    [x + 200, 950],
    [x, 950],
  ],
  particleDistance: 12,
})
const sameXY = (a, b) => assert(Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.03, JSON.stringify([a, b]))
function workPath(path) {
  const rel = relative(file('runtime/work'), resolve(path))
  assert(!isAbsolute(rel) && !rel.split(sep).includes('..'), 'Expected isolated working copy')
}
await withMD(async (client, invoke) => {
  let revision
  async function call(name, args = {}) {
    const r = await invoke(name, args)
    assert.equal(r.status, 'ok', JSON.stringify(r))
    if (r.jobId) report.jobs.push(name)
    return r
  }
  async function reject(name, args, re) {
    const r = await client.callTool({ name, arguments: args })
    assert(r.isError, 'Should reject ' + name)
    assert.match(r.structuredContent.message, re)
    report.refusals.push({ tool: name, reason: r.structuredContent.message })
  }
  const caps = await call('md_capabilities')
  assert.equal(caps.version, '2025.1.107')
  assert(['0.3.0', '0.4.0', '0.5.0'].includes(caps.pluginVersion))
  assert.equal(caps.editOperations.length, 21)
  assert((await client.listTools()).tools.some((t) => t.name === 'md_edit'))
  const start = await call('md_inspect')
  assert(
    start.revision === caps.revision &&
      !start.patternCount &&
      !start.seamCount &&
      !start.unsaved &&
      !start.avatarCount &&
      !start.avatars.length &&
      start.fabricCount === 1 &&
      ['NULL', 'Untitled_MD', ''].includes(start.project) &&
      (!start.path || start.path.replaceAll('\\', '/').endsWith('/Preset/Project/MD/Untitled_MD.zprj')),
    'Stop before writes. Requires an untouched new MD project.',
  )
  report.md = caps.version
  report.plugin = caps.pluginVersion
  revision = start.revision
  async function apply(plan) {
    assert.equal(plan.applied, false)
    assert.equal(plan.revision, revision)
    const result = await call('md_apply', { planId: plan.planId })
    assert.equal(result.previousRevision, revision)
    assert.equal(result.verification, 'passed', JSON.stringify(result.readback))
    revision = result.revision
    return result
  }
  const doc = async (action, opts = {}) =>
    apply(await call('md_document', { expectedRevision: revision, action, ...opts }))
  const batch = async (...operations) =>
    apply(await call('md_plan', { expectedRevision: revision, operations }))
  async function artifact(tool, args) {
    const r = await call(tool, { expectedRevision: revision, ...args })
    revision = r.revision
    assert((await call('md_verify', { category: r.category, id: r.artifact.id })).verified)
    return r
  }
  const checkpoint = async (label) =>
    (await artifact('md_checkpoint', { action: 'create', label })).artifact.id
  const capture = async () => {
    const r = await artifact('md_export', { format: 'json' })
    assert(r.topologyAvailable && r.fullEdgesResolved, r.topologyError)
  }
  const topo = async (section, pattern) => {
    const r = await call('md_topology', { section, ...(pattern !== undefined ? { pattern } : {}) })
    assert.equal(r.revision, revision)
    assert(r.available)
    return r[section]
  }
  const one = async (p) => (await topo('patterns', p))[0]
  const checkPoint = async (p, e, k, xy) => sameXY((await one(p)).lines[e].points[k].xy, xy)
  const req = (operations) => ({ operations, expectedRevision: revision })
  const edit = async (...operations) => {
    const plan = await call('md_edit', req(operations))
    assert(plan.autoCheckpoint && plan.diagram && !plan.replacesScene)
    const result = await apply(plan)
    assert(result.topologyAvailable)
    workPath(result.path)
    assert((await call('md_verify', { id: result.checkpoint.id, category: 'checkpoints' })).verified)
    assert((await call('md_verify', { id: result.topologyExport.id, category: 'exports' })).verified)
    report.plans.push({
      ops: operations.map((o) => o.op),
      strategy: plan.strategy,
      rebuild: plan.rebuild,
      mapping: result.readback.indexMap,
      seamCount: result.seamCount,
      verification: result.verification,
    })
    return result
  }
  const blank = await checkpoint('v0.3 original blank')
  await batch(panel(A.name, 0), panel(B.name, 300))
  await capture()
  const before = (await one(B)).shapeId
  await reject('md_edit', req([{ op: 'vertex.move', pattern: A, vertex: 0, to: [200, 1200] }]), /Duplicate/)
  await reject(
    'md_edit',
    req([
      {
        op: 'internal.create',
        pattern: A,
        points: [
          [10, 1000],
          [5000, 950],
        ],
      },
    ]),
    /outside/,
  )
  const originalCorner = (await one(A)).lines[0].points[0].id
  const shape = await edit(
    { op: 'vertex.move', pattern: A, vertex: originalCorner, to: [-10, 1200] },
    { op: 'curve.bend', pattern: A, edge: 0, offsetMm: 30 },
  )
  await checkPoint(A, 0, 0, [-10, 1200])
  await checkPoint(A, 0, 1, [95, 1230])
  assert.equal((await one(B)).shapeId, before)
  const delta = await call('md_diff', { fromId: shape.checkpoint.id })
  assert(delta.includesTopology && !delta.equal)
  await pass('corner, curve and unaffected piece', {
    corner: (await one(A)).lines[0].points[0].xy,
    through: (await one(A)).lines[0].points[1].xy,
    otherShapeIdStable: true,
    measurements: shape.readback.measurements.map(({ ref, ...m }) => m),
  })
  const cid = (await one(A)).lines[0].points[1].id
  await edit(
    { op: 'curve.move', pattern: A, edge: 0, control: cid, dy: 5 },
    { op: 'curve.insert', pattern: A, edge: 0, index: 0, to: [42, 1220] },
  )
  await checkPoint(A, 0, 2, [95, 1235])
  await edit(
    { op: 'curve.remove', pattern: A, edge: 0, control: 0 },
    { op: 'vertex.insert', pattern: A, edge: 2, t: 0.5 },
  )
  assert.equal((await one(A)).lines.length, 5)
  await checkPoint(A, 3, 0, [100, 950])
  await edit(
    { op: 'vertex.remove', pattern: A, vertex: 3 },
    { op: 'curve.set', pattern: A, edge: 0, controls: [] },
  )
  assert.equal((await one(A)).lines[0].points.length, 2)
  await pass('insert, remove and straighten', (await one(A)).lines.length)
  await edit({
    op: 'internal.create',
    pattern: A,
    points: [
      [20, 1100],
      [80, 1100],
    ],
  })
  const line = (await topo('internals', A))[0]
  await edit(
    {
      op: 'internal.set',
      pattern: A,
      internal: line.id,
      points: [
        [20, 1100],
        [100, 1100],
      ],
    },
    { op: 'internal.move', pattern: A, internal: 0, dy: -20 },
    { op: 'internal.copy', pattern: A, internal: 0, dy: 40 },
  )
  let internal = await topo('internals', A)
  assert.equal(internal.length, 2)
  sameXY(internal[1].lines[0].points[0].xy, [20, 1120])
  await edit(
    { op: 'internal.transform', pattern: A, internal: 1, degrees: 90 },
    { op: 'internal.remove', pattern: A, internal: 0 },
  )
  internal = await topo('internals', A)
  assert.equal(internal.length, 1)
  sameXY(internal[0].lines[0].points[0].xy, [60, 1080])
  await pass(
    'internal create, reshape, move, copy, rotate and remove',
    internal[0].lines[0].points.map((p) => p.xy),
  )
  const add = { op: 'seam.add', a: A, edgeA: 1, b: B, edgeB: 3 }
  await edit(add)
  await reject('md_edit', req([add]), /Repeated/)
  await reject('md_edit', req([{ op: 'vertex.insert', pattern: A, edge: 1 }]), /detach/)
  // Reflect a sewn pair twice, including both an open line and a closed shape.
  const loop = [
    [110, 1140],
    [155, 1140],
    [155, 1070],
    [110, 1070],
  ]
  const reflect = { op: 'pattern.transform', patterns: [A, B], mirror: 'x', pivot: [250, 1075] }
  const mirrorState = async (flipped) => {
    const [g] = await topo('seams')
    const { a, b } = g.pairs[0]
    assert.equal(a.pattern, (await one(A)).index)
    assert.equal(b.pattern, (await one(B)).index)
    const edges = [a.edge, b.edge]
    const directions = [a.direction, b.direction]
    assert.deepEqual(edges, flipped ? [2, 0] : [1, 3])
    assert.deepEqual(directions, [!flipped, flipped])
    const lines = await topo('internals', A)
    assert.deepEqual(
      lines.map((i) => i.closed),
      [false, true],
    )
    const open = lines[0].lines[0].points.map((p) => p.xy)
    const closed = lines[1].lines.map((l) => l.points[0].xy)
    const expected = ([x, y]) => [flipped ? 500 - x : x, y]
    assert.deepEqual(
      open,
      [
        [60, 1080],
        [60, 1160],
      ].map(expected),
    )
    assert.deepEqual(closed, loop.map(expected))
    return { edges, directions, open, closed }
  }
  await edit({ op: 'internal.create', pattern: A, points: loop, closed: true })
  const originalPair = await mirrorState(false)
  await edit(reflect)
  const mirroredPair = await mirrorState(true)
  await edit(reflect)
  assert.deepEqual(await mirrorState(false), originalPair)
  await edit({ op: 'internal.remove', pattern: A, internal: 1 })
  await pass('double mirror with sewing, open and closed internals', { originalPair, mirroredPair })
  const group = (await topo('seams'))[0]
  await edit({ op: 'seam.reverse', seam: group.name, side: 'b' })
  const reversed = (await topo('seams'))[0]
  assert.notEqual(reversed.pairs[0].b.direction, group.pairs[0].b.direction)
  await edit({ op: 'seam.set', seam: 0, edgeA: 0, edgeB: 2, forwardB: false })
  const pairs = (await topo('seams'))[0].pairs
  assert.deepEqual([pairs[0].a.edge, pairs[0].b.edge], [0, 2])
  await edit({ op: 'seam.remove', seam: 0 })
  assert.equal((await topo('seams')).length, 0)
  await pass('real sew, reverse, re-pair and detach', [0, 2])
  await edit({ op: 'pattern.transform', patterns: [A, B], dx: 10, dy: 5 })
  await checkPoint(A, 0, 0, [0, 1205])
  await edit({
    op: 'pattern.transform',
    patterns: [A, B],
    degrees: 90,
    pivot: [0, 1205],
    scaleX: 1.2,
    scaleY: 0.8,
  })
  await checkPoint(A, 1, 0, [0, 1457])
  await edit({ op: 'pattern.transform', patterns: [A], mirror: 'x', pivot: [0, 1205] })
  await checkPoint(A, 1, 0, [-200, 1217])
  await edit({ op: 'pattern.duplicate', pattern: A, name: 'V03_C', dx: 550 })
  assert.equal((await topo('internals', { name: 'V03_C' })).length, 1)
  await edit({ op: 'pattern.remove', pattern: { name: 'V03_C' } })
  assert.equal((await topo('patterns')).length, 2)
  await pass('translate, scale, rotate, mirror, duplicate and remove', (await one(A)).lines[1].points[0].xy)
  const saved = await doc('saveAs', { name: 'V03_edited' })
  workPath(saved.path)
  assert((await call('md_verify', { id: saved.results[0].artifact.id, category: 'exports' })).verified)
  const cp = await checkpoint('v0.3 edited rectangle')
  await doc('new')
  await doc('restore', { checkpointId: cp })
  await capture()
  await checkPoint(A, 1, 0, [-200, 1217])
  assert.equal((await topo('internals', A)).length, 1)
  await pass('save as, close, reopen and verify', true)
  const loaded = await doc('open', { asset: 'inbox/Atlantic.zprj' })
  workPath(loaded.path)
  assert.equal(await hash(loaded.path), original)
  await capture()
  const front = { name: 'Front' },
    back = { name: 'Back' }
  const other = await one(back)
  const initialLine = (await one(front)).lines[1]
  const neckline = initialLine.points[2]
  const dress = await edit({ op: 'curve.move', pattern: front, edge: 1, control: neckline.id, dy: -8 })
  await checkPoint(front, 1, 2, [neckline.xy[0], neckline.xy[1] - 8])
  const editedLine = (await one(front)).lines[1]
  const retained = await one(back)
  assert.equal(retained.shapeId, other.shapeId)
  assert.deepEqual(retained.lines, other.lines)
  assert.equal(dress.avatarCount, 1)
  assert.equal(dress.seamCount, 4)
  const diag = await call('md_diagnose')
  assert.equal(diag.resolvedPairs, 4)
  assert.equal(diag.errors, 0)
  await pass('Atlantic neckline and 4 preserved oriented seam pairs', dress.readback.seamPairs)
  const sample = await doc('saveAs', { name: 'Atlantic_neckline_8mm' })
  workPath(sample.path)
  const editedFile = sample.results[0].artifact
  assert((await call('md_verify', { id: editedFile.id, category: 'exports' })).verified)
  assert.equal(await hash(sample.path), editedFile.sha256)
  await doc('restore', { checkpointId: dress.checkpoint.id })
  await capture()
  const restoredLine = (await one(front)).lines[1]
  const measure = (line) => ({ point: line.points[2].xy, lengthMm: line.mm })
  assert.deepEqual(measure(restoredLine), measure(initialLine))
  assert.equal((await topo('seams')).length, 4)
  const restored = await call('md_diff', { fromId: dress.checkpoint.id })
  assert(restored.includesTopology && restored.equal, JSON.stringify(restored.changes).slice(0, 800))
  await pass('restore original neckline and seams', {
    before: measure(initialLine),
    after: measure(editedLine),
    restored: measure(restoredLine),
    savedSha256: editedFile.sha256,
    backUnchangedDuringEdit: true,
    avatarCount: dress.avatarCount,
    resolvedPairs: diag.resolvedPairs,
    diagnosticErrors: diag.errors,
    restoredDifferences: restored.total,
  })
  const finish = await doc('new')
  assert(!finish.unsaved && !finish.patternCount && !finish.seamCount && !finish.avatarCount)
  assert((await call('md_diff', { fromId: blank })).equal)
  assert.equal(await hash(source), original)
  const exercised = new Set(report.plans.flatMap((p) => p.ops))
  assert(caps.editOperations.every((op) => exercised.has(op)))
  await pass('all edit actions, clean exit and original SHA-256', { edits: exercised.size, sha256: original })
  report.finishedUtc = new Date().toISOString()
  await writeFile(file('runtime/acceptance-v03.json'), JSON.stringify(report, null, 2) + '\n')
})
