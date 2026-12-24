// Real MD regression. Generates both point cache formats, records and checks replay in the host.
import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { readFile, writeFile, unlink } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { basename, dirname, join } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'
import { withMD } from './client.mjs'

const file = (s) => fileURLToPath(new URL('../' + s, import.meta.url))
const name = 'MotionTest_' + randomUUID().slice(0, 8)
const obj = [
  'v -80 800 -100',
  'v 80 800 -100',
  'v 80 900 -100',
  'v -80 900 -100',
  'v -80 800 100',
  'v 80 800 100',
  'v 80 900 100',
  'v -80 900 100',
  'f 1 4 3',
  'f 1 3 2',
  'f 5 6 7',
  'f 5 7 8',
  'f 1 2 6',
  'f 1 6 5',
  'f 2 3 7',
  'f 2 7 6',
  'f 3 4 8',
  'f 3 8 7',
  'f 4 1 5',
  'f 4 5 8',
  '',
].join('\n')
const coords = (text) =>
  text
    .split('\n')
    .filter((s) => s.startsWith('v '))
    .map((s) => s.trim().split(/\s+/).slice(1, 4).map(Number))
const base = coords(obj)
const count = 16
function cache(pc2) {
  const head = pc2 ? 32 : 8 + count * 4
  const buf = Buffer.alloc(head + 12 * base.length * count)
  if (pc2) {
    buf.write('POINTCACHE2')
    buf.writeInt32LE(1, 12)
    buf.writeInt32LE(base.length, 16)
    buf.writeFloatLE(1, 24)
    buf.writeInt32LE(count, 28)
  } else {
    buf.writeInt32BE(count)
    buf.writeInt32BE(base.length, 4)
    for (let i = 0; i < count; i++) buf.writeFloatBE(i / 30, 8 + 4 * i)
  }
  let offset = head
  for (let i = 0; i < count; i++)
    for (const [x, y, z] of base) {
      const row = pc2 ? [x / 10, -z / 10, (y + i * 5) / 10] : [x + 10 * i, y, z]
      for (const v of row) {
        if (pc2) buf.writeFloatLE(v, offset)
        else buf.writeFloatBE(v, offset)
        offset += 4
      }
    }
  return buf
}
const asset = (ext) => 'inbox/' + name + '.' + ext
const report = {}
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
  async function call(tool, args = {}) {
    let r = await invoke(tool, args)
    for (let i = 0; ['running', 'queued'].includes(r.status) && i < 1800; i++) {
      await wait(1000)
      r = await invoke('md_job', { sessionId: r.sessionId, jobId: r.jobId })
    }
    assert.equal(r.status, 'ok', JSON.stringify(r))
    return r
  }
  async function reject(tool, args, pattern) {
    const r = await client.callTool({ name: tool, arguments: args })
    assert(r.isError)
    assert.match(r.structuredContent.message, pattern)
  }
  const caps = await call('md_capabilities')
  assert.equal(caps.version, '2025.1.107')
  assert.equal(caps.pluginVersion, '0.5.0')
  assert(caps.animation.blenderAvailable && caps.animation.native.RunAnimationRecording)
  assert.equal((await client.listTools()).tools.length, 18)
  const s = await call('md_inspect')
  assert(
    s.revision === caps.revision &&
      !s.unsaved &&
      !s.patternCount &&
      !s.seamCount &&
      !s.avatarCount &&
      !s.avatars.length &&
      s.fabricCount === 1 &&
      ['NULL', 'Untitled_MD', ''].includes(s.project) &&
      (!s.path ||
        s.path === 'NULL' ||
        s.path.replaceAll('\\', '/').endsWith('/Preset/Project/MD/Untitled_MD.zprj')),
    'Start from an untouched blank project',
  )
  const initial = (await call('md_animation', { action: 'status' })).timeline
  assert.deepEqual(initial.playback, initial.simulation)
  assert(
    Number.isInteger(initial.frame) &&
      initial.frame >= initial.playback[0] &&
      initial.frame <= initial.playback[1],
  )
  let rev = s.revision
  async function run(tool, args) {
    const p = await call(tool, { expectedRevision: rev, ...args })
    if (!p.planId) {
      rev = p.revision
      return p
    }
    assert(!p.applied)
    const r = await call('md_apply', { planId: p.planId })
    assert.equal(r.previousRevision, rev)
    if (p.autoCheckpoint) assert(r.checkpoint)
    assert.equal(r.verification, args.action === 'record' ? 'partial' : 'passed', JSON.stringify(r.readback))
    rev = r.revision
    return r
  }
  const anim = (action, settings = {}) => run('md_animation', { action, ...settings })
  const ops = (...operations) => run('md_plan', { operations })
  const progress = async (recordingId, action = 'progress') => {
    const r = await call('md_animation', { action, recordingId })
    rev = r.revision
    assert.notEqual(r.recording.state, 'failed', JSON.stringify(r.recording))
    return r
  }
  const save = async (settings) => {
    const r = await run('md_export', settings)
    assert((await call('md_verify', { category: 'exports', id: r.artifact.id })).verified)
    return r.artifact
  }
  const blank = await run('md_checkpoint', { action: 'create', label: 'Before animation test' })
  report.version = caps.version
  report.plugin = caps.pluginVersion
  const created = []
  try {
    for (const [ext, data] of [
      ['obj', Buffer.from(obj)],
      ['mdd', cache(false)],
      ['pc2', cache(true)],
    ]) {
      const path = file(asset(ext))
      await writeFile(path, data, { flag: 'wx' })
      created.push([path, data])
      assert.deepEqual((await call('md_assets', { extension: ext, query: basename(path) })).assets, [
        asset(ext),
      ])
    }
    await ops(
      panel('Qa05_A', -150),
      panel('Qa05_B', 140),
      { op: 'pattern.sew', a: 0, edgeA: 1, b: 1, edgeB: 3, forwardA: true, forwardB: false },
      { op: 'fabric.set', fabric: 0, color: '#276282' },
    )
    await ops({ op: 'uv.layout', mode: 'pack', margin: 0.01 })
    await ops({ op: 'avatar.import', asset: asset('obj') })
    const bad = await call('md_animation', {
      action: 'bind',
      expectedRevision: rev,
      avatar: 0,
      asset: asset('mdd'),
      unit: 'm',
    })
    await reject('md_apply', { planId: bad.planId }, /Point order|units differ/)
    assert.equal((await call('md_inspect')).revision, rev)
    for (const ext of ['pc2', 'mdd']) {
      const motion = await anim('bind', {
        avatar: 0,
        asset: asset(ext),
        ...(ext === 'pc2' ? { fps: 30, unit: 'cm', axes: ['X', 'Z', '-Y'] } : { referenceObj: asset('obj') }),
      })
      assert.deepEqual(
        motion.samples.map((p) => p.frame),
        [0, 7, 15],
      )
      assert(motion.samples.every((p) => p.maxErrorMm < 0.05))
      const scene = await call('md_inspect')
      assert.deepEqual([scene.patternCount, scene.seamCount, scene.avatarCount], [2, 1, 1])
      assert.equal(scene.avatars[0], motion.avatar.name)
      await anim('seek', { frame: 6 })
      const readback = await save({ format: 'obj', includeGarment: false, includeAvatar: true })
      const pt = readback.obj.bounds[0]
      assert(
        Math.abs(pt[0] - (ext === 'mdd' ? -20 : -80)) < 0.05 &&
          Math.abs(pt[1] - (ext === 'pc2' ? 830 : 800)) < 0.05,
      )
      await anim('seek', { frame: 0 })
      report[ext] = { samples: motion.samples, frame6Bounds: readback.obj.bounds }
      console.log('PASS', ext, 'collider with position readback', JSON.stringify(motion.samples))
    }
  } finally {
    for (const [path, data] of created) if ((await readFile(path)).equals(data)) await unlink(path)
  }
  const range = await anim('range', { playback: [0, 15], simulation: [3, 12] })
  report.timeline = range.timeline
  assert.deepEqual(range.timeline.simulation, [3, 12])
  assert.deepEqual(range.timeline.playback, [0, 15])
  await reject('md_animation', { action: 'record', expectedRevision: rev, preRoll: 4 }, /Pre-roll/)
  const start = await anim('record', { preRoll: 3 })
  await reject('md_document', { action: 'new', expectedRevision: rev }, /Recording in progress/)
  let p
  for (let i = 0; i < 10; i++) {
    p = await progress(start.recordingId)
    if (p.recording.capturedFrames >= 2) break
  }
  const stop = await progress(start.recordingId, 'cancel')
  await wait(450)
  const stopped = await progress(start.recordingId)
  assert.equal(stopped.recording.state, 'cancelled')
  assert.deepEqual(stopped.recording, stop.recording)
  assert.equal(stopped.timeline.frame, stop.recording.currentFrame)
  assert(stopped.recording.capturedFrames >= 2 && stopped.recording.capturedFrames < 10)
  await reject(
    'md_export',
    { expectedRevision: rev, format: 'animation', recordingId: start.recordingId },
    /allowPartial/,
  )
  const partial = await save({ format: 'animation', recordingId: start.recordingId, allowPartial: true })
  assert.equal(partial.animation.partial, true)
  assert.equal(partial.animation.frames, stopped.recording.capturedFrames)
  report.cancelled = { frames: partial.animation.frames, stoppedAt: stopped.timeline.frame }
  console.log('PASS progress, conflicting writes, cancellation and explicit partial export', report.cancelled)
  const recording = await anim('record', { preRoll: 3, unifiedUV: true, maps, textureSize: 512 })
  let seen = -1
  for (let i = 0; i < 100; i++) {
    p = await progress(recording.recordingId)
    assert(p.recording.progress >= seen)
    seen = p.recording.progress
    if (p.recording.state === 'completed') break
  }
  const take = p.recording
  assert.equal(take.verification, 'passed', JSON.stringify(take))
  assert.equal(take.preRollCompleted, 3)
  assert.equal(take.nativeAdvances, 12)
  assert.equal(take.capturedFrames, 10)
  assert.equal(p.timeline.frame, 12)
  const out = await save({ format: 'animation', makeBlend: true, recordingId: recording.recordingId })
  assert.equal(out.animation.verification, 'passed')
  assert.equal(out.animation.blender.objects.length, 2)
  assert.equal(out.animation.blender.images, 6)
  assert.equal(out.animation.frames, 10)
  assert(out.files.some((f) => basename(f.path) === 'garment.blend'))
  const raw = await readFile(join(dirname(out.path), 'garment.mdd'))
  assert.equal(raw.readInt32BE(0), 10)
  const n = raw.readInt32BE(4)
  assert.equal(n, take.mesh.vertexCount)
  assert.equal(raw.length, 48 + 120 * n)
  assert(!raw.subarray(48, 48 + 12 * n).equals(raw.subarray(-12 * n)))
  report.take = {
    ...take.mesh,
    frames: take.capturedFrames,
    preRoll: take.preRollCompleted,
    nativeAdvances: take.nativeAdvances,
    verification: take.verification,
    blender: out.animation.blender,
    replay: [],
  }
  for (const frame of [3, 8, 12]) {
    await anim('seek', { frame })
    const live = await save({
      format: 'obj',
      singleObject: false,
      includeHidden: true,
      unifiedUV: true,
      createUnifiedTexture: false,
    })
    assert.equal(live.obj.topologySha256, take.mesh.topologySha256)
    const pts = coords(await readFile(live.path, 'utf8'))
    let worst = 0
    assert.equal(pts.length, n)
    for (let j = 0; j < n; j++) {
      const index = 48 + ((frame - 3) * n + j) * 12
      worst = Math.max(worst, Math.hypot(...pts[j].map((v, k) => v - raw.readFloatBE(index + 4 * k))))
    }
    assert(worst < 0.05)
    report.take.replay.push({ frame, maxErrorMm: Number(worst.toFixed(7)) })
  }
  console.log('PASS native replay, ten MDD frames, two Blender pieces and six textures', out.id)
  await run('md_document', { action: 'new' })
  await anim('range', { playback: initial.playback, simulation: initial.simulation })
  await anim('seek', { frame: initial.frame })
  const finish = await call('md_inspect')
  assert(!finish.unsaved && !finish.patternCount && !finish.avatarCount && !finish.seamCount)
  assert((await call('md_diff', { fromId: blank.artifact.id })).equal)
  assert.deepEqual((await call('md_animation', { action: 'status' })).timeline, initial)
  report.cleanExit = true
  await writeFile(file('runtime/acceptance-v05.json'), JSON.stringify(report, null, 2) + '\n')
  console.log('PASS original empty scene and timeline restored')
})
