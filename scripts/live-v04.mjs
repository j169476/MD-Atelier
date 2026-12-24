// End-to-end MD test. Only the small OBJ fixture below is needed.
import assert from 'node:assert/strict'
import { readFile, writeFile, unlink } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { basename, dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { setTimeout as wait } from 'node:timers/promises'
import { PNG } from 'pngjs'
import { withMD } from './client.mjs'

const file = (path) => fileURLToPath(new URL('../' + path, import.meta.url))
const cube = [
  '# Asymmetric collider in centimeters',
  'v 2 4 6',
  'v 22 4 6',
  'v 22 44 6',
  'v 2 44 6',
  'v 2 4 66',
  'v 22 4 66',
  'v 22 44 66',
  'v 2 44 66',
  'f 1 4 3 2',
  'f 5 6 7 8',
  'f 1 2 6 5',
  'f 2 3 7 6',
  'f 3 4 8 7',
  'f -5 -8 -4 -1',
  '',
].join('\n')
const maps = ['diffuse', 'normal', 'roughness', 'metalness', 'opacity', 'displacement']
const panel = (name, x) => ({
  op: 'pattern.create',
  name,
  particleDistance: 15,
  points: [
    [x, 1200],
    [x + 200, 1200],
    [x + 200, 950],
    [x, 950],
  ],
})

await withMD(async (client, invoke) => {
  const call = async (name, args = {}) => {
    let r = await invoke(name, args)
    for (let i = 0; r.status === 'running' && i < 240; i++) {
      await wait(1000)
      r = await invoke('md_job', { jobId: r.jobId, sessionId: r.sessionId })
    }
    assert.equal(r.status, 'ok', JSON.stringify(r))
    return r
  }
  const caps = await call('md_capabilities')
  assert.equal(caps.version, '2025.1.107')
  assert(['0.4.0','0.5.0'].includes(caps.pluginVersion))
  assert(caps.obj.native.importOBJW && caps.obj.native.pack && caps.obj.native.fit)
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
    'An untouched empty project is required. Stopped before writes.',
  )
  const report = { version: caps.version, plugin: caps.pluginVersion }
  let revision = start.revision
  const plan = (...operations) => call('md_plan', { expectedRevision: revision, operations })
  async function apply(p, expected = 'passed') {
    assert.equal(p.applied, false)
    assert.equal(p.revision, revision)
    const r = await call('md_apply', { planId: p.planId })
    assert.equal(r.previousRevision, revision)
    revision = r.revision
    if (p.autoCheckpoint) assert(r.checkpoint)
    assert.equal(r.verification, expected, JSON.stringify(r.readback))
    return r
  }
  async function artifact(name, args) {
    const r = await call(name, { expectedRevision: revision, ...args })
    revision = r.revision
    assert((await call('md_verify', { category: r.category, id: r.artifact.id })).verified)
    return r.artifact
  }
  const obj = (settings) => artifact('md_export', { format: 'obj', ...settings })
  const initial = await artifact('md_checkpoint', { action: 'create', label: 'Before OBJ regression' })
  await apply(
    await plan(
      panel('Qa04_A', 0),
      panel('Qa04_B', 300),
      { op: 'fabric.set', fabric: 0, color: '#276282' },
      { op: 'pattern.sew', a: 0, edgeA: 1, b: 1, edgeB: 3, forwardA: true, forwardB: false },
    ),
  )
  const asset = 'inbox/Qa04_' + randomUUID().slice(0, 8) + '.obj'
  const path = file(asset)
  await writeFile(path, cube, { flag: 'wx' })
  try {
    const assets = await call('md_assets', { extension: 'obj', query: basename(path) })
    assert.deepEqual(assets.assets, [asset])
    const op = { op: 'avatar.import', asset, unit: 'cm', axes: ['X', 'Z', '-Y'], translationMm: [5, 11, 17] }
    const p = await plan(op)
    assert(p.autoCheckpoint && !p.replacesScene && p.obj.geometryOnly)
    assert.deepEqual([p.obj.vertexCount, p.obj.faceCount], [8, 6])
    const added = await apply(p)
    assert.deepEqual([added.avatarCount, added.patternCount, added.seamCount], [1, 2, 1])
    const only = { includeAvatar: true, includeGarment: false, singleObject: false }
    const a = (await obj(only)).obj
    assert.deepEqual([a.vertexCount, a.faceCount], [8, 12])
    assert.deepEqual(a.bounds, [
      [25, 71, -423],
      [225, 671, -23],
    ])
    const b = (await obj({ ...only, unit: 'm', axes: ['Y', 'Z', '-X'] })).obj
    assert.deepEqual(b.bounds, [
      [0.071, -0.423, -0.225],
      [0.671, -0.023, -0.025],
    ])
    const second = await apply(await plan({ op: 'avatar.import', asset, translationMm: [500, 0, 0] }))
    assert.deepEqual([second.avatarCount, second.patternCount, second.seamCount], [2, 2, 1])
    const c = (await obj(only)).obj
    assert.equal(c.vertexCount, 16)
    assert.deepEqual(c.bounds, [
      [25, 4, -423],
      [522, 671, 66],
    ])
    report.avatar = { firstMm: a.bounds, transformedM: b.bounds, bothMm: c.bounds, count: second.avatarCount }
    console.log('PASS append two collision avatars, check transformed geometry and existing sewing')
  } finally {
    if ((await readFile(path, 'utf8')) === cube) await unlink(path)
  }

  const motion = (await apply(await plan({ op: 'simulate', steps: 5 }))).results[0]
  assert.equal(motion.completedSteps, 5)
  assert.equal(motion.state, 'changed')
  assert.equal(motion.before.topologySha256, motion.after.topologySha256)
  assert.equal(motion.before.correspondenceSha256, motion.after.correspondenceSha256)
  assert.equal(motion.before.vertexCount, motion.displacementMm.count)
  assert(motion.displacementMm.max > 0 && motion.displacementMm.median <= motion.displacementMm.p95)
  assert(motion.allGroupsResolved && motion.patterns.length === 2)
  assert(motion.patterns.every((p) => p.stretch.ratio.count > 0 && p.displacementMm.count > 0))
  report.simulation = motion
  const batch = (await apply(await plan({ op: 'simulate', steps: 2, stepMode: 'batch' }), 'partial'))
    .results[0]
  assert.equal(batch.completedSteps, null)
  assert.equal(batch.successfulCalls, 1)
  report.batch = {
    stepEvidence: batch.stepEvidence,
    verification: batch.verification,
    completedSteps: batch.completedSteps,
  }
  console.log('PASS measured garment motion and explicit batch uncertainty', motion.displacementMm)

  for (const mode of ['fit', 'pack']) {
    const r = await apply(await plan({ op: 'uv.layout', mode, margin: 0.01 }))
    const uv = r.results[0].uv
    assert(uv.complete && uv.insideUnitTile)
    assert(Math.abs(Math.min(...uv.bounds[0]) - 0.01) < 1e-5)
    report[mode] = uv.bounds
  }
  const coordinates = await obj({ unifiedUV: true, createUnifiedTexture: false })
  assert(coordinates.obj.uv.insideUnitTile)
  const baked = await obj({
    unifiedUV: true,
    maps,
    textureSize: 512,
    singleObject: false,
    packageZip: true,
    diffuseColorCombined: true,
    excludeAmbient: true,
    relativeMargin: true,
    bakeMargin: 0.01,
    fillSeamSize: 8,
    infiniteSeams: false,
  })
  const info = baked.obj
  assert.equal(info.verification, 'passed', JSON.stringify(info.issues))
  assert.equal(info.vertexCount, motion.after.vertexCount)
  assert(info.uv.complete && info.uv.insideUnitTile)
  assert(baked.files.some((f) => basename(f.path) === 'garment.zip' && f.bytes > 0))
  const mtl = await readFile(join(dirname(baked.path), 'garment.mtl'), 'utf8')
  assert.doesNotMatch(mtl, /^(?:Ka|map_Ka)\s|[A-Za-z]:[\\/]|[.][.][\\/]/m)
  assert.match(mtl, /^Kd 1(?:\.0+)? 1(?:\.0+)? 1(?:\.0+)?$/m)
  for (const key of maps) {
    const [map] = info.maps[key]
    assert.deepEqual(map.pixels, [512, 512])
    assert.equal(map.tile, 1001)
    assert(mtl.includes(' ' + map.path))
    const png = PNG.sync.read(await readFile(join(dirname(baked.path), map.path)))
    assert.equal(png.width, 512)
    if (key === 'diffuse') assert(png.data.includes(Buffer.from('276282ff', 'hex')))
  }
  report.atlas = { uv: info.uv, maps: info.maps, verification: info.verification, filesVerified: true }
  console.log('PASS portable single-tile six-map bundle', baked.id)

  const end = await apply(await call('md_document', { action: 'new', expectedRevision: revision }))
  assert(!end.unsaved && !end.patternCount && !end.avatarCount && !end.seamCount)
  assert((await call('md_diff', { fromId: initial.id })).equal)
  report.cleanExit = true
  await writeFile(file('runtime/acceptance-v04.json'), JSON.stringify(report, null, 2) + '\n')
  console.log('PASS clean exit')
})
