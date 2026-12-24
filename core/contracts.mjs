import { readFileSync } from 'node:fs'
import Ajv from 'ajv'

const catalog = JSON.parse(readFileSync(new URL('./operations.json', import.meta.url), 'utf8'))
const ops = Object.keys(catalog.operations)
const edits = JSON.parse(readFileSync(new URL('./edits.json', import.meta.url), 'utf8'))
const editOps = Object.keys(edits.operations)
const choices = (...values) => ({ type: 'string', enum: values })
const count = { type: 'integer', minimum: 0 }
const id = { type: 'string', pattern: '^[0-9a-f]{32}$' }
const revision = { type: 'string', pattern: '^[0-9a-f]{24}$' }
const flag = { type: 'boolean' }
const objUnits = ['mm', 'cm', 'm', 'in', 'ft']
const axes = { type: 'array', minItems: 3, maxItems: 3, items: choices('X', 'Y', 'Z', '-X', '-Y', '-Z') }
const objFields = {
  axes,
  unit: choices(...objUnits),
  includeGarment: flag,
  includeHidden: flag,
  includeInternal: flag,
  weld: choices('native', 'welded', 'unwelded'),
  unifiedUV: flag,
  createUnifiedTexture: flag,
  maps: {
    type: 'array',
    minItems: 1,
    maxItems: 6,
    uniqueItems: true,
    items: choices('diffuse', 'normal', 'metalness', 'roughness', 'opacity', 'displacement'),
  },
  textureSize: { type: 'integer', enum: [128, 256, 512, 1024, 2048, 4096, 8192] },
  bakeMargin: { type: 'number', minimum: 0, maximum: 8192 },
  relativeMargin: flag,
  fillSeamSize: { type: 'integer', minimum: 0, maximum: 4096 },
  infiniteSeams: flag,
  diffuseColorCombined: flag,
  excludeAmbient: flag,
  opacityMap: flag,
  metadata: flag,
  exportFabric: flag,
  packageZip: flag,
}
const page = { offset: count, limit: { type: 'integer', minimum: 1, maximum: 100 } }
const object = (properties, required = []) => ({
  type: 'object',
  properties,
  required,
  additionalProperties: false,
})
const name = { type: 'string', minLength: 1, maxLength: 256 }
const number = { type: 'number' }
const frame = { ...count, maximum: 99999 }
const interval = { type: 'array', minItems: 2, maxItems: 2, items: frame }
const tolerance = { ...number, minimum: 0, maximum: 10000 }
const xy = { type: 'array', minItems: 2, maxItems: 2, items: number }
const selector = (prefix, more = {}) => {
  const ref = { type: 'string', pattern: '^' + prefix + '_[a-f0-9]{24}$' }
  return {
    anyOf: [
      count,
      ref,
      { ...object({ index: count, name, ref, uuid: name, ...more }), minProperties: 1, maxProperties: 1 },
    ],
  }
}
const pattern = selector('p', { nativeId: count })
const fabric = selector('f')
const target = (selector, fields) => ({
  type: 'array',
  minItems: 1,
  maxItems: 64,
  items: object({ target: selector, fields: { ...object(fields), minProperties: 1 } }, ['target', 'fields']),
})
const edges = { type: 'array', minItems: 1, maxItems: 512, uniqueItems: true, items: count }
const group = object({ pattern, edges }, ['pattern', 'edges'])
const point = { anyOf: [xy, object({ pattern, point: count }, ['pattern', 'point'])] }
const measureFields = {
  distance: ['points'],
  angle: ['points'],
  edge: ['pattern', 'edge'],
  edges: ['pattern', 'edges'],
  compare: ['a', 'b'],
  perimeter: ['pattern'],
  area: ['pattern'],
  bounds: ['pattern'],
}
const tool = (name, description, properties = {}, required = []) => ({
  name,
  description,
  inputSchema: object(properties, required),
  annotations: {
    readOnlyHint: !['md_apply', 'md_checkpoint', 'md_export', 'md_animation'].includes(name),
    openWorldHint: false,
  },
})

export const tools = [
  tool(
    'md_capabilities',
    'Check live Marvelous Designer connection, version, project, revision and operation names. Start here.',
  ),
  tool(
    'md_help',
    'List md_plan and md_edit operations, or use topic=md_export for OBJ texture options. Works offline.',
    { topic: choices(...ops, ...editOps, 'md_export', 'md_animation') },
  ),
  tool(
    'md_inspect',
    'Inspect live MD fields. Geometry includes indexed 2D corners and native edge lengths. Use index, ref or one unique selector. null means unavailable. Use md_topology for verified export detail.',
    {
      section: choices(
        'scene',
        'geometry',
        'arrangements',
        'selection',
        'fabrics',
        'seams',
        'avatars',
        'simulation',
      ),
      pattern,
      fabric,
      selectedOnly: flag,
      query: name,
      ...page,
    },
  ),
  tool(
    'md_document',
    'Read document status or checkpoint history. new, open (asset), saveAs (name without extension) and restore (checkpointId) require expectedRevision and return an unapplied plan. Check it, then call md_apply.',
    {
      action: choices('status', 'history', 'new', 'open', 'saveAs', 'restore'),
      expectedRevision: revision,
      name: { ...name, maxLength: 64 },
      asset: { ...name, maxLength: 512 },
      checkpointId: id,
      ...page,
    },
  ),
  tool(
    'md_topology',
    'Read native JSON bound to this revision. For curves, internal lines and seam intervals, first md_export format=json explicitly, then re-inspect. Never exports on its own.',
    { section: choices('patterns', 'internals', 'seams'), pattern, ...page },
  ),
  tool(
    'md_measure',
    'Measure 2D geometry in mm, mm² or degrees. For distance or angle supply two or three points (vertex second). For compare give two groups a,b of pattern and edges, optional toleranceMm (default 1).',
    {
      kind: choices(...Object.keys(measureFields)),
      pattern,
      edge: count,
      edges,
      a: group,
      b: group,
      toleranceMm: tolerance,
      points: { type: 'array', minItems: 2, maxItems: 3, items: point },
    },
    ['kind'],
  ),
  tool(
    'md_diagnose',
    'Check 2D geometry, references, fabric assignment and resolved whole-edge seam pairs. Inspect gaps and warnings. Optional toleranceMm for seam length differences (default 1).',
    { toleranceMm: tolerance, ...page },
  ),
  tool(
    'md_diff',
    'Compare a v0.2 checkpoint fromId with current observed fields, or a second checkpoint toId. No project switch. Default numeric tolerance 0.01.',
    { fromId: id, toId: id, tolerance, areaToleranceMm2: tolerance, ...page },
    ['fromId'],
  ),
  tool(
    'md_assets',
    'Search the local MD asset library and project inbox. Use returned asset IDs unchanged for imports.',
    {
      extension: choices('zfab', 'avt', 'zpac', 'zprj', 'obj', 'mdd', 'pc2'),
      query: { type: 'string', maxLength: 100 },
      ...page,
    },
  ),
  tool(
    'md_view',
    'Live MD viewport PNG (3d) or a 2D corner diagram (2d). With view=2d and exportId from a JSON export, draw that saved pattern with spline points instead of the current scene.',
    { view: choices('3d', '2d'), exportId: id },
  ),
  tool(
    'md_plan',
    'Validate an ordered list without modifying MD. Get operation fields via md_help. Use revision from the latest inspection. Inspect the affected pieces and replacement flag before applying.',
    {
      expectedRevision: revision,
      operations: {
        type: 'array',
        minItems: 1,
        maxItems: 32,
        items: {
          type: 'object',
          properties: { op: choices(...ops) },
          required: ['op'],
          additionalProperties: true,
        },
      },
    },
    ['expectedRevision', 'operations'],
  ),
  tool(
    'md_edit',
    'Plan 2D vertex/curve, internal line, seam and piece edits after explicit md_export format=json. Use the export revision. Get each operation via md_help. Review preview, rebuild list and warnings before md_apply. Rebuilding can reset drape, IDs and unavailable properties.',
    {
      expectedRevision: revision,
      operations: {
        type: 'array',
        minItems: 1,
        maxItems: 32,
        items: {
          type: 'object',
          properties: { op: choices(...editOps) },
          required: ['op'],
          additionalProperties: true,
        },
      },
    },
    ['expectedRevision', 'operations'],
  ),
  tool(
    'md_apply',
    'Apply a plan once on its original, unchanged scene. May change the working path to a new ZPRJ copy. On timeout query md_job. Inspect and verify the result.',
    { planId: id },
    ['planId'],
  ),
  tool(
    'md_job',
    'Read a previous or pending request using both IDs returned by the bridge. Never resubmit uncertain writes.',
    { sessionId: id, jobId: id },
    ['sessionId', 'jobId'],
  ),
  tool(
    'md_checkpoint',
    'List the last 30 ZPRJ checkpoints, or create one with expectedRevision. Create changes the live path to a new work copy. Restore using project.restore via md_plan.',
    {
      action: choices('create', 'list'),
      expectedRevision: revision,
      label: { ...name, maxLength: 80 },
      note: { type: 'string', maxLength: 500 },
      ...page,
    },
    ['action'],
  ),
  tool(
    'md_animation',
    'Read status. bind (MDD or PC2 to an existing OBJ avatar by index), range (inclusive playback and simulation), seek and record require expectedRevision and produce a plan for md_apply. progress or cancel by recordingId. See md_help topic=md_animation. Native 30 fps.',
    {
      action: choices('status', 'bind', 'range', 'seek', 'record', 'progress', 'cancel'),
      expectedRevision: revision,
      recordingId: id,
      frame,
      playback: interval,
      simulation: interval,
      preRoll: frame,
      outputFps: { type: 'integer', minimum: 1, maximum: 240 },
      avatar: count,
      asset: { ...name, maxLength: 512 },
      referenceObj: { ...name, maxLength: 512 },
      fps: { ...number, minimum: 1, maximum: 240 },
      axes,
      unit: objFields.unit,
      scale: { ...number, minimum: 0.0001, maximum: 1000 },
      translationMm: {
        type: 'array',
        minItems: 3,
        maxItems: 3,
        items: { ...number, minimum: -100000, maximum: 100000 },
      },
      unifiedUV: flag,
      maps: objFields.maps,
      textureSize: objFields.textureSize,
    },
    ['action'],
  ),
  tool(
    'md_export',
    'Export to a new directory. JSON binds topology and may change UUIDs. ZPRJ changes the work path. OBJ unifiedUV defaults to baking diffuse. Use uv.layout separately for one tile. For animation give recordingId and optionally makeBlend. Check artifact.obj or artifact.animation.',
    {
      expectedRevision: revision,
      format: choices('zprj', 'zpac', 'obj', 'fbx', 'glb', 'png', 'json', 'animation'),
      recordingId: id,
      makeBlend: flag,
      allowPartial: flag,
      ...objFields,
      includeAvatar: flag,
      singleObject: flag,
      thin: flag,
      scale: { type: 'number', minimum: 0.0001, maximum: 1000 },
    },
    ['expectedRevision', 'format'],
  ),
  tool(
    'md_verify',
    'Check observed scene fields against expect, or re-read all artifact files and compare SHA-256 via category and id.',
    {
      expect: {
        ...object({
          revision,
          projectId: id,
          project: name,
          unsaved: flag,
          patternCount: count,
          seamCount: count,
          fabricCount: count,
          avatarCount: count,
          seamPairs: {
            type: 'array',
            minItems: 1,
            maxItems: 64,
            items: object({ a: pattern, b: pattern, edgeA: count, edgeB: count, present: flag }, [
              'a',
              'edgeA',
              'b',
              'edgeB',
            ]),
          },
          patterns: target(pattern, {
            edgeCount: count,
            internalCount: count,
            name,
            uuid: name,
            position: xy,
            areaMm2: number,
            particleDistance: number,
            layer: { type: 'integer' },
            fabric: count,
            selected: flag,
            grainDegrees: number,
            collisionMm: number,
            solidify: flag,
            freeze: flag,
            strengthen: flag,
            hide3D: flag,
            lock: flag,
          }),
          fabrics: target(fabric, {
            name,
            color: { type: 'string', pattern: '^#[0-9a-fA-F]{6}$' },
            roughness: number,
            metalness: number,
          }),
        }),
        minProperties: 1,
      },
      category: choices('exports', 'checkpoints'),
      id,
      tolerance,
      areaToleranceMm2: tolerance,
    },
  ),
]
const ajv = new Ajv({ allErrors: true })
const planValidators = new Map([
  [
    'avatar.import',
    ajv.compile(
      object(
        {
          op: choices('avatar.import'),
          asset: { ...name, maxLength: 512, pattern: '\\.(?:[oO][bB][jJ]|[aA][vV][tT])$' },
          axes,
          unit: objFields.unit,
          scale: { ...number, minimum: 0.0001, maximum: 1000 },
          translationMm: {
            type: 'array',
            minItems: 3,
            maxItems: 3,
            items: { ...number, minimum: -100000, maximum: 100000 },
          },
          autoTranslate: flag,
        },
        ['op', 'asset'],
      ),
    ),
  ],
  [
    'simulate',
    ajv.compile(
      object(
        {
          op: choices('simulate'),
          steps: { type: 'integer', minimum: 1, maximum: 300 },
          stepMode: choices('counted', 'batch'),
          stretchLimit: { ...number, minimum: 1, maximum: 100 },
        },
        ['op', 'steps'],
      ),
    ),
  ],
  [
    'uv.layout',
    ajv.compile(
      object(
        {
          op: choices('uv.layout'),
          mode: choices('fit', 'pack'),
          margin: { ...number, minimum: 0, maximum: 0.25 },
        },
        ['op', 'mode'],
      ),
    ),
  ],
])
const editTypes = {
  piece: pattern,
  pieces: { type: 'array', minItems: 1, maxItems: 32, items: pattern },
  target: { anyOf: [count, name] },
  controls: { type: 'array', maxItems: 64, items: xy },
  xy,
  mm: { ...number, minimum: -10000, maximum: 10000 },
  polyline: {
    type: 'array',
    minItems: 2,
    maxItems: 128,
    items: { type: 'array', minItems: 2, maxItems: 3, items: number },
  },
  ratio: { ...number, exclusiveMinimum: 0, exclusiveMaximum: 1 },
  index: count,
  bool: flag,
  name: { ...name, maxLength: 80 },
  scale: { ...number, minimum: 0.01, maximum: 100 },
  axis: choices('x', 'y'),
  side: choices('a', 'b', 'both'),
  degrees: { ...number, minimum: -360, maximum: 360 },
}
const editValidators = new Map(
  editOps.map((op) => {
    const fields = edits.operations[op].fields
    const properties = Object.fromEntries(
      Object.entries(fields).map(([key, typ]) => [key.replace(/\?$/, ''), editTypes[typ]]),
    )
    return [
      op,
      ajv.compile(
        object({ op: choices(op), ...properties }, [
          'op',
          ...Object.keys(fields).filter((k) => !k.endsWith('?')),
        ]),
      ),
    ]
  }),
)
const validators = new Map(tools.map((t) => [t.name, ajv.compile(t.inputSchema)]))
export function validate(name, args) {
  const validate = validators.get(name)
  if (!validate) throw Error('Unknown tool')
  if (!validate(args)) throw Error(ajv.errorsText(validate.errors).slice(0, 600))
  const transform = (o) => {
    if (o.unit !== undefined && o.scale !== undefined) throw Error('Use unit or scale, not both')
    if (o.axes && new Set(o.axes.map((a) => a.at(-1))).size !== 3)
      throw Error('OBJ axes must be a signed permutation')
  }
  if (name === 'md_export') {
    if (args.format === 'animation') {
      fields(['expectedRevision', 'format', 'recordingId'], ['allowPartial', 'makeBlend'])
      return
    }
    if (['allowPartial', 'makeBlend', 'recordingId'].some((k) => k in args))
      throw Error('Animation options require format=animation')
    if (args.format !== 'obj' && Object.keys(objFields).some((k) => k in args))
      throw Error('OBJ options require format=obj')
    if (args.format === 'obj') {
      transform(args)
      if (args.includeGarment === false && !args.includeAvatar) throw Error('Nothing selected for OBJ')
      if (args.createUnifiedTexture && !args.unifiedUV) throw Error('Texture baking requires unifiedUV')
      if (
        (!args.unifiedUV || args.createUnifiedTexture === false) &&
        ['maps', 'textureSize', 'bakeMargin', 'relativeMargin', 'infiniteSeams', 'fillSeamSize'].some(
          (k) => k in args,
        )
      )
        throw Error('Bake options require unified UV texture creation')
      const size = args.textureSize ?? 2048
      if (args.fillSeamSize > size / 2 || args.bakeMargin > (args.relativeMargin === false ? size : 1))
        throw Error('OBJ margin or seam fill too large')
    }
  }
  if (name === 'md_plan') {
    for (const [index, o] of args.operations.entries()) {
      const check = planValidators.get(o.op)
      if (!check) continue
      if (!check(o)) throw Error('Operation ' + index + ' ' + ajv.errorsText(check.errors).slice(0, 450))
      if (o.op !== 'simulate' && args.operations.length !== 1) throw Error(o.op + ' requires a separate plan')
      if (o.op === 'avatar.import') {
        if (/\.avt$/i.test(o.asset) && Object.keys(o).length !== 2)
          throw Error('AVT import accepts only asset')
        transform(o)
      }
    }
  }
  if (name === 'md_edit') {
    for (const [index, op] of args.operations.entries()) {
      const check = editValidators.get(op.op)
      if (!check(op)) throw Error('Edit ' + index + ' ' + ajv.errorsText(check.errors).slice(0, 450))
    }
  }
  function fields(required, allowed = []) {
    if (
      !required.every((k) => Object.hasOwn(args, k)) ||
      Object.keys(args).some((k) => ![...required, ...allowed].includes(k))
    )
      throw Error('Expected fields ' + required.join(', ') + ' optional ' + allowed.join(', '))
  }
  if (name === 'md_animation') {
    const required = ['action', 'expectedRevision']
    switch (args.action) {
      case 'status':
        fields(['action'], ['recordingId'])
        break
      case 'progress':
      case 'cancel':
        fields(['action', 'recordingId'])
        break
      case 'seek':
        fields([...required, 'frame'])
        break
      case 'range':
        fields(required, ['playback', 'simulation'])
        if (!args.playback && !args.simulation) throw Error('Specify playback or simulation')
        for (const r of [args.playback, args.simulation])
          if (r && r[0] >= r[1]) throw Error('Ranges must be increasing')
        if (
          args.playback &&
          args.simulation &&
          (args.simulation[0] < args.playback[0] || args.simulation[1] > args.playback[1])
        )
          throw Error('Simulation outside playback')
        break
      case 'record':
        fields(required, ['preRoll', 'unifiedUV', 'maps', 'textureSize', 'outputFps'])
        if (!args.unifiedUV && (args.maps || args.textureSize)) throw Error('Enable unifiedUV to bake maps')
        break
      case 'bind':
        fields(
          [...required, 'avatar', 'asset'],
          ['referenceObj', 'unit', 'scale', 'translationMm', 'axes', 'fps'],
        )
        transform(args)
        if (!/\.(mdd|pc2)$/i.test(args.asset) || /\.pc2$/i.test(args.asset) !== 'fps' in args)
          throw Error('Use MDD with embedded times or PC2 with source fps')
        if (args.referenceObj && !/\.obj$/i.test(args.referenceObj)) throw Error('Expected OBJ reference')
        break
    }
  }
  if (name === 'md_document') {
    const action = args.action ?? 'status'
    if (action === 'status') fields([], ['action'])
    else if (action === 'history') fields(['action'], ['offset', 'limit'])
    else
      fields([
        'action',
        'expectedRevision',
        ...{ open: ['asset'], saveAs: ['name'], restore: ['checkpointId'], new: [] }[action],
      ])
  }
  if (name === 'md_measure') {
    fields(['kind', ...measureFields[args.kind]], args.kind === 'compare' ? ['toleranceMm'] : [])
    if (args.points && args.points.length !== (args.kind === 'angle' ? 3 : 2))
      throw Error('Wrong point count')
  }
  if (name === 'md_checkpoint') {
    if (args.action === 'list') fields(['action'], ['limit', 'offset'])
    else fields(['action', 'expectedRevision'], ['label', 'note'])
  }
  if (name === 'md_inspect') {
    const section = args.section ?? 'scene'
    if (section === 'simulation') fields(['section'])
    else if (!['scene', 'selection', 'geometry'].includes(section))
      fields(['section'], ['query', 'offset', 'limit', ...(section === 'fabrics' ? ['fabric'] : [])])
  }
  if (name === 'md_view' && args.exportId && args.view !== '2d') throw Error('exportId requires a 2D view')
  if (
    name === 'md_verify' &&
    !(args.expect
      ? !args.id && !args.category
      : args.category && args.id && args.tolerance === undefined && args.areaToleranceMm2 === undefined)
  )
    throw Error('Supply either expect, or both category and id')
  if (name === 'md_export' && !['obj', 'fbx', 'glb'].includes(args.format) && Object.keys(args).length > 2)
    throw Error('Mesh options require OBJ, FBX or GLB')
}
export function help(topic) {
  if (!topic)
    return {
      topics: ops,
      editTopics: editOps,
      exportTopic: 'md_export',
      animationTopic: 'md_animation',
      editWorkflow:
        'md_export format=json → md_topology → md_edit → review rebuild and preview → md_apply → md_verify → md_document saveAs',
      workflow: 'md_inspect → md_plan → md_apply → md_inspect / md_view → md_export → md_verify',
    }
  if (topic === 'md_animation')
    return {
      tool: topic,
      workflow:
        'status → bind → range → seek or record → progress / cancel → md_export format=animation. For each plan supply expectedRevision, review then md_apply once. Poll the returned recordingId. Reread the revision after recording.',
      actions: {
        status: { action: 'status' },
        bind: { action: 'bind', avatar: 0, asset: 'inbox/body.mdd', unit: 'mm' },
        range: { action: 'range', playback: [0, 60], simulation: [10, 60] },
        seek: { action: 'seek', frame: 10 },
        record: {
          action: 'record',
          preRoll: 10,
          unifiedUV: true,
          maps: ['diffuse', 'normal'],
          textureSize: 1024,
        },
        progress: { action: 'progress', recordingId: '<id>' },
        cancel: { action: 'cancel', recordingId: '<id>' },
      },
      export: { format: 'animation', recordingId: '<id>', makeBlend: true },
      notes: [
        'Blender converts MDD or PC2 to an animated replacement for the selected collider. Match frame zero or specify referenceObj. PC2 requires source fps. Native samples are at 30 fps.',
        'Playback is native. Simulation range is project and session scoped. Pre-roll advances frames before simulation start. Only captured frames are exported.',
        'Choose maps at record time. A cancelled take needs allowPartial and two captured frames.',
      ],
    }
  if (topic === 'md_export')
    return {
      tool: topic,
      help: 'Use a separate uv.layout plan to change UV placement if needed. unifiedUV defaults to a diffuse bake. Set createUnifiedTexture=false for coordinates only. Check artifact.obj.verification, uv, maps, issues and warnings. Use md_verify to rehash files.',
      example: {
        format: 'obj',
        unifiedUV: true,
        textureSize: 2048,
        maps: objFields.maps.items.enum,
        packageZip: true,
      },
      fields: tools.find((t) => t.name === topic).inputSchema.properties,
      axes: 'Each output axis takes one signed input axis. Use unit or scale. Defaults are mm and XYZ.',
      weld: 'Check md_capabilities.obj.native.explicitWeld. Use native in MD 2025.1.107.',
    }
  const entry = catalog.operations[topic] ?? edits.operations[topic]
  const types = editOps.includes(topic) ? { ...catalog.types, ...edits.types } : catalog.types
  return {
    ...entry,
    tool: editOps.includes(topic) ? 'md_edit' : 'md_plan',
    optionalSuffix: '?',
    types: Object.fromEntries(Object.values(entry.fields).map((t) => [t, types[t]])),
  }
}
