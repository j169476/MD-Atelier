// Integration test for this installation. All mutations go through a fresh real stdio MCP client.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { resolve, relative, sep, basename } from 'node:path'
import { withMD } from './client.mjs'

const file = (name) => fileURLToPath(new URL('../' + name, import.meta.url))
const digest = async (path) =>
  createHash('sha256')
    .update(await readFile(path))
    .digest('hex')
const source = file('inbox/Atlantic.zprj')
const before = await digest(source)
const points = [
  [-100, 1200],
  [100, 1200],
  [100, 950],
  [-100, 950],
]
const report = { startedUtc: new Date().toISOString(), sourceSha256: before, checks: [], jobs: {} }
function passed(what, data = true) {
  console.log('PASS', what, JSON.stringify(data))
  report.checks.push({ check: what, result: data })
}
const isWorking = (path) => path && !relative(file('runtime/work'), resolve(path)).split(sep).includes('..')

await withMD(async (client, invoke) => {
  async function call(name, args = {}) {
    const res = await invoke(name, args)
    if (res.status !== 'ok') throw Error(JSON.stringify(res))
    if (res.jobId) report.jobs[name] = (report.jobs[name] ?? 0) + 1
    return res
  }
  async function reject(name, args, reason) {
    const res = await client.callTool({ name, arguments: args })
    assert.equal(res.isError, true, 'Unexpectedly accepted ' + name)
    assert.match(res.structuredContent.message, reason)
    return res.structuredContent.message
  }
  const caps = await call('md_capabilities')
  assert.equal(caps.version, '2025.1.107')
  assert(['0.2.0', '0.3.0', '0.4.0', '0.5.0'].includes(caps.pluginVersion))
  assert.equal(caps.operations.length, ['0.4.0', '0.5.0'].includes(caps.pluginVersion) ? 18 : 17)
  assert((await client.listTools()).tools.length >= 16)
  const start = await call('md_inspect')
  assert(
    start.revision === caps.revision &&
      !start.unsaved &&
      !start.patternCount &&
      !start.seamCount &&
      !start.avatarCount &&
      !start.avatars.length &&
      start.fabricCount === 1 &&
      ['NULL', 'Untitled_MD', ''].includes(start.project) &&
      (!start.path ||
        start.path === 'NULL' ||
        start.path.replaceAll('\\', '/').endsWith('/Preset/Project/MD/Untitled_MD.zprj')),
    'Requires an untouched new, empty MD project. Stopped before writes.',
  )
  report.version = caps.version
  report.plugin = caps.pluginVersion
  passed('clean startup, legacy tools and operations', caps.version)
  let revision = start.revision
  async function artifact(name, args) {
    const r = await call(name, { expectedRevision: revision, ...args })
    revision = r.revision
    assert((await call('md_verify', { id: r.artifact.id, category: r.category })).verified)
    return r
  }
  async function apply(p, expected = 'passed') {
    assert.equal(p.applied, false)
    assert.equal(p.revision, revision)
    const r = await call('md_apply', { planId: p.planId })
    assert.equal(r.previousRevision, revision)
    revision = r.revision
    assert.equal(r.verification, expected, JSON.stringify(r.readback))
    if (p.replacesScene) assert(r.checkpoint && r.projectId !== p.projectId)
    else assert.equal(p.projectId, r.projectId)
    return r
  }
  const plan = (operations) => call('md_plan', { expectedRevision: revision, operations })
  const doc = async (action, extra = {}) =>
    apply(await call('md_document', { action, ...extra, expectedRevision: revision }))
  const cp = (label) =>
    artifact('md_checkpoint', {
      action: 'create',
      label,
      note: 'Temporary MD Atelier v0.2 acceptance fixture',
    })
  const initial = await cp('v0.2 blank')
  const created = await apply(
    await plan([
      {
        op: 'pattern.create',
        name: 'QA_Rect',
        points,
        ref: 'test',
        particleDistance: 10,
        fabric: { name: start.fabrics[0].name },
      },
    ]),
  )
  assert(isWorking(created.path))
  const panel = (await call('md_inspect', { section: 'geometry', pattern: { name: 'QA_Rect' } })).patterns[0]
  assert.deepEqual(panel.points, points)
  assert.equal(panel.refScope, 'nativeUUID')
  const pattern = panel.ref
  const vertex = (point) => ({ pattern, point })
  const m = (kind, args) => call('md_measure', { kind, ...args })
  const measurements = {
    distance: (await m('distance', { points: [vertex(0), vertex(1)] })).mm,
    angle: (await m('angle', { points: [vertex(0), vertex(1), vertex(2)] })).degrees,
    edge: (await m('edge', { pattern: { nativeId: panel.nativeId }, edge: 1 })).mm,
    chain: (await m('edges', { pattern: { uuid: panel.uuid }, edges: [0, 1] })).mm,
    perimeter: (await m('perimeter', { pattern })).mm,
    area: (await m('area', { pattern })).areaMm2,
  }
  const box = await m('bounds', { pattern })
  measurements.dimensions = [box.widthMm, box.heightMm]
  assert(Math.abs(measurements.area - 50000) <= 0.1)
  assert.deepEqual(
    { ...measurements, area: 50000 },
    { distance: 200, angle: 90, edge: 250, chain: 450, perimeter: 900, area: 50000, dimensions: [200, 250] },
  )
  passed('2D native rectangle', measurements)
  const base = await cp('v0.2 rectangle')
  assert((await call('md_document', { action: 'history', limit: 1 })).checkpoints[0].id === base.artifact.id)
  const saved = await doc('saveAs', { name: 'QA_Rect_v02' })
  assert(isWorking(saved.path))
  assert.equal(basename(saved.path), 'QA_Rect_v02.zprj')
  assert.notEqual(resolve(saved.path), resolve(saved.results[0].artifact.path))
  assert((await call('md_verify', { category: 'exports', id: saved.results[0].artifact.id })).verified)
  const move = { op: 'pattern.move', pattern, dx: 35, dy: 15 }
  const stale = await plan([move])
  const change = await plan([{ op: 'pattern.set', pattern, name: 'QA_Moved', selected: true }, move])
  await apply(change)
  await reject('md_apply', { planId: stale.planId }, /Stale plan/)
  await reject('md_apply', { planId: change.planId }, /consumed/)
  const selected = await call('md_inspect', { section: 'selection' })
  assert.equal(selected.patterns[0].ref, pattern)
  const expected = {
    patterns: [
      {
        target: pattern,
        fields: { name: 'QA_Moved', position: [35, 1090], areaMm2: 50000, edgeCount: 4, selected: true },
      },
    ],
  }
  assert((await call('md_verify', { expect: expected })).verified)
  assert.equal((await call('md_verify', { expect: { patternCount: 99 } })).verification, 'failed')
  assert.equal(
    (await call('md_verify', { expect: { patterns: [{ target: pattern, fields: { freeze: true } }] } }))
      .verification,
    'unverified',
  )
  const delta = await call('md_diff', { fromId: base.artifact.id })
  const changed = delta.changes.map((x) => x.field)
  assert(changed.includes('patterns[0].name') && changed.includes('patterns[0].position'))
  assert(!changed.includes('patterns[0].areaMm2'))
  passed('named copy, rename, selection, movement, stale and consumed plans', changed)
  const later = await cp('v0.2 moved')
  assert.equal(
    (await call('md_diff', { fromId: base.artifact.id, toId: later.artifact.id })).total,
    delta.total,
  )
  const internal = {
    op: 'pattern.internal',
    pattern,
    points: [
      [-15, 1000],
      [50, 1070],
    ],
    closed: false,
  }
  const outside = {
    ...internal,
    pattern: 0,
    points: [
      [8700, 8200],
      [9100, 8500],
    ],
  }
  await reject('md_plan', { expectedRevision: revision, operations: [outside] }, /outside/)
  await apply(await plan([internal]), 'unverified')
  const data = await artifact('md_export', { format: 'json' })
  assert(data.topologyAvailable, data.topologyError)
  const topo = await call('md_topology')
  const pts = topo.patterns[0].internals[0].LineList[0].PointList
  assert.deepEqual(
    pts.map((p) => [p.Position.x, p.Position.y]),
    internal.points,
  )
  assert(
    (await call('md_verify', { expect: { patterns: [{ target: 0, fields: { internalCount: 1 } }] } }))
      .verified,
  )
  passed('internal line recovered from native JSON', internal.points)
  const restored = await doc('restore', { checkpointId: base.artifact.id })
  assert(isWorking(restored.path))
  assert.notEqual(resolve(restored.path), resolve(base.artifact.path))
  assert(!(await call('md_topology')).available)
  await reject('md_inspect', { pattern }, /stale/)
  const diff = await call('md_diff', { fromId: base.artifact.id })
  assert(diff.equal, JSON.stringify(diff.changes))
  passed('checkpoint restore, invalidated handles and topology, remaining differences', diff.total)
  const copied = await apply(
    await plan([
      { op: 'pattern.copy', pattern: { name: 'QA_Rect' }, name: 'QA_Rect', dx: 300, dy: 0, ref: 'other' },
      { op: 'pattern.sew', a: 0, edgeA: 1, b: 'other', edgeB: 3 },
    ]),
  )
  assert.equal(copied.patternCount, 2)
  assert.equal(copied.seamCount, 1)
  await reject('md_inspect', { pattern: { name: 'QA_Rect' } }, /Ambiguous/)
  const pair = { a: 0, edgeA: 1, b: 1, edgeB: 3 }
  const sewn = await artifact('md_export', { format: 'json' })
  assert(sewn.fullEdgesResolved, sewn.topologyError)
  assert((await call('md_verify', { expect: { seamPairs: [pair] } })).verified)
  await reject(
    'md_plan',
    { expectedRevision: revision, operations: [{ op: 'pattern.sew', ...pair }] },
    /Repeated/,
  )
  const different = await plan([{ op: 'pattern.sew', a: 0, edgeA: 0, b: 1, edgeB: 2 }])
  assert.equal(different.applied, false)
  passed('copy, new seam, ambiguous names and selective cross-batch rejection', pair)
  const blank = await doc('new')
  assert.equal(blank.patternCount, 0)
  const loaded = await doc('open', { asset: 'inbox/Atlantic.zprj' })
  assert(isWorking(loaded.path))
  assert.equal(await digest(loaded.path), before)
  assert.equal(loaded.patternCount, 2)
  assert.equal(loaded.seamCount, 4)
  assert.equal(loaded.avatarCount, 1)
  const scene = await call('md_inspect', { section: 'geometry', limit: 1 })
  assert.equal(scene.nextOffset, 1)
  const sim = await call('md_inspect', { section: 'simulation' })
  const fabrics = await call('md_inspect', { section: 'fabrics', fabric: { name: 'Atlantic' } })
  const seams = await call('md_inspect', { section: 'seams' })
  assert.deepEqual(fabrics.fabrics[0].patterns, [0, 1])
  assert.equal(seams.total, 4)
  assert(
    (
      await call('md_verify', {
        expect: { fabrics: [{ target: fabrics.fabrics[0].ref, fields: { color: '#17536F' } }] },
      })
    ).verified,
  )
  assert.equal((await call('md_inspect', { section: 'avatars' })).total, 1)
  assert.equal((await call('md_document')).revision, revision)
  const seam = { op: 'pattern.sew', a: 0, edgeA: 0, b: 1, edgeB: 2 }
  const testPlan = (op) => ({ operations: [op], expectedRevision: revision })
  const unavailable = await reject('md_plan', testPlan(seam), /Unresolved/)
  assert((await call('md_diagnose')).gaps.some((g) => g.check === 'seamPairs'))
  passed('Atlantic copy and live-only diagnostics', {
    seams: seams.total,
    avatars: loaded.avatarCount,
    quality: sim.simulation.quality,
    missingProof: unavailable,
  })
  const nativeJson = await artifact('md_export', { format: 'json' })
  assert(nativeJson.topologyAvailable && nativeJson.fullEdgesResolved, nativeJson.topologyError)
  const t = await call('md_topology', { section: 'seams' })
  const pairs = t.seams.flatMap((g) => g.pairs.map(({ a, b }) => [a.pattern, a.edge, b.pattern, b.edge]))
  assert.deepEqual(pairs, [
    [0, 0, 1, 2],
    [0, 2, 1, 0],
    [0, 4, 1, 6],
    [0, 6, 1, 4],
  ])
  const seamPairs = pairs.map(([a, edgeA, b, edgeB]) => ({ a, edgeA, b, edgeB }))
  assert((await call('md_verify', { expect: { seamPairs } })).verified)
  const side = await m('compare', {
    a: { pattern: { name: 'Front' }, edges: [4] },
    b: { pattern: { name: 'Back' }, edges: [6] },
    toleranceMm: 0.05,
  })
  assert(side.withinTolerance)
  const diagnosis = await call('md_diagnose')
  assert.equal(diagnosis.resolvedPairs, 4)
  assert.equal(diagnosis.errors, 0)
  const curves = (await call('md_topology', { pattern: { name: 'Front' } })).patterns[0].lines
  assert(curves.some((line) => line.points.length > 2))
  passed('Atlantic full-edge pairs and curves', {
    pairs,
    sideMm: [side.a.mm, side.b.mm],
    deltaMm: side.deltaMm,
    gaps: diagnosis.gaps,
  })
  const blocked = [
    await reject('md_plan', testPlan(seam), /Repeated/),
    await reject('md_plan', testPlan({ ...seam, a: 1, edgeA: 2, b: 0, edgeB: 0 }), /Repeated/),
    await reject('md_plan', testPlan(outside), /outside/),
  ]
  const approximate = await plan([
    {
      ...internal,
      pattern: 0,
      points: [
        [-400, 960],
        [-365, 1000],
      ],
      curvePolicy: 'controlPolygon',
    },
  ])
  assert(approximate.warnings.length)
  assert.equal((await call('md_document')).revision, revision)
  assert.equal(await digest(source), before)
  passed('negative plans refused, scene revision unchanged', blocked)
  const final = await doc('new')
  assert(!final.unsaved && !final.patternCount && !final.avatarCount && !final.seamCount)
  assert((await call('md_diff', { fromId: initial.artifact.id })).equal)
  assert.equal(await digest(source), before)
  passed('clean exit, original SHA-256 unchanged', before)
  report.finishedUtc = new Date().toISOString()
  await writeFile(file('runtime/acceptance-v02.json'), JSON.stringify(report, null, 2) + '\n')
})
