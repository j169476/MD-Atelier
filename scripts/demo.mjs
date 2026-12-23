import { readFile } from 'node:fs/promises'
import { withMD } from './client.mjs'

const recipe = JSON.parse(await readFile(new URL('../examples/atlantic.json', import.meta.url)))
await withMD(async (_client, call) => {
  const initial = await call('md_inspect')
  if (
    initial.status !== 'ok' ||
    initial.patternCount ||
    initial.avatars.length ||
    initial.fabricCount !== 1 ||
    initial.seamCount ||
    initial.unsaved
  )
    throw Error('The Atlantic demo requires a clean, empty MD project with one default fabric.')
  let revision = initial.revision
  async function invoke(name, args) {
    const data = await call(name, args)
    if (data.status !== 'ok') throw Error(JSON.stringify(data))
    return data
  }
  async function batch(operations) {
    const plan = await invoke('md_plan', { expectedRevision: revision, operations })
    if (plan.replacesScene) throw Error('Unexpected project switch')
    const done = await invoke('md_apply', { planId: plan.planId })
    revision = done.revision
    console.log(operations.map((op) => op.op).join(', '), done.jobId)
  }
  const cp = await invoke('md_checkpoint', { action: 'create', expectedRevision: revision })
  console.log('Original project checkpoint', cp.artifact.id)
  revision = cp.revision
  await batch([{ op: 'avatar.import', asset: recipe.avatar }])
  const { arrangements } = await invoke('md_inspect', { section: 'arrangements' })
  const placement = recipe.placement.map(({ point, ...op }) => {
    const hits = arrangements.filter((a) => a.info.ArrangementName === point)
    if (hits.length !== 1) throw Error('Unavailable arrangement point ' + point)
    return { ...op, arrangement: hits[0].index }
  })
  await batch(recipe.draft)
  await batch([...placement, ...recipe.seams])
  await batch(recipe.drape)
  await batch(recipe.finish)
  const check = await invoke('md_verify', { expect: { revision, patternCount: 2, seamCount: 4 } })
  if (!check.verified) throw Error('Unexpected pattern or seam count')
  for (const format of ['zprj', 'png', 'glb']) {
    const out = await invoke('md_export', { format, expectedRevision: revision })
    revision = out.revision
    const reread = await invoke('md_verify', { category: 'exports', id: out.artifact.id })
    if (!reread.verified) throw Error('File verification failed')
    console.log(format, out.artifact.path)
  }
})
