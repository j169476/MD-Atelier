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
const page = { offset: count, limit: { type: 'integer', minimum: 1, maximum: 100 } }
const object = (properties, required = []) => ({
  type: 'object',
  properties,
  required,
  additionalProperties: false,
})
const name = { type: 'string', minLength: 1, maxLength: 256 }
const number = { type: 'number' }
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
    readOnlyHint: !['md_apply', 'md_checkpoint', 'md_export'].includes(name),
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
    'List md_plan topics and md_edit fine editing topics, with examples and limits. Works offline.',
    { topic: choices(...ops, ...editOps) },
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
    { extension: choices('zfab', 'avt', 'zpac', 'zprj'), query: { type: 'string', maxLength: 100 }, ...page },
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
    'md_export',
    'Export into a new local directory. JSON binds md_topology and can change native UUIDs. Re-inspect after export. Mesh options apply to OBJ, FBX and GLB. ZPRJ switches MD to a working copy.',
    {
      expectedRevision: revision,
      format: choices('zprj', 'zpac', 'obj', 'fbx', 'glb', 'png', 'json'),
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
      editWorkflow:
        'md_export format=json → md_topology → md_edit → review rebuild and preview → md_apply → md_verify → md_document saveAs',
      workflow: 'md_inspect → md_plan → md_apply → md_inspect / md_view → md_export → md_verify',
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
