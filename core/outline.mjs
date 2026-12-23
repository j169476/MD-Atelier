import { PNG } from 'pngjs'

// Interpolate through native polyline points. Curved spans end at straight
// vertices so sharp corners at seam boundaries are not rounded over.
function smooth(line) {
  if (line.length < 3) return line.slice(0, -1)
  const path = []
  for (let i = 0; i < line.length - 1; i++) {
    const a = line[i - 1] ?? line[i],
      b = line[i],
      c = line[i + 1],
      d = line[i + 2] ?? c
    for (let j = 0; j < 12; j++) {
      const t = j / 12
      path.push(
        [0, 1].map(
          (k) =>
            b[k] +
            0.5 *
              t *
              (c[k] -
                a[k] +
                t * (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k] + t * (3 * b[k] - a[k] - 3 * c[k] + d[k]))),
        ),
      )
    }
  }
  return path
}

export function plannedOutlines(ops) {
  const outlines = ops
    .filter((op) => op.op === 'pattern.create')
    .map(({ name, points }, index) => {
      const line = [points[0]],
        path = []
      for (const p of [...points.slice(1), points[0]]) {
        line.push(p)
        if (!p[2]) {
          path.push(...smooth(line))
          line.splice(0, line.length - 1)
        }
      }
      return { index, name, points: path, anchors: points }
    })
  return { outlines, fabrics: [] }
}

export function savedOutlines(json) {
  const fabrics = json.FabricList.map((f) => ({ color: f.strBaseColorHexCode, name: f.FabricName }))
  const outlines = json.PatternList.map((p, index) => {
    const lines = p.ShapeInfo.LineList.map((line) =>
      line.PointList.map(({ Position }) => [Position.x, Position.y]),
    )
    return {
      index,
      name: p.Name,
      points: lines.flatMap(smooth),
      anchors: lines.map((line) => line[0]),
      fabric: json.FabricList.findIndex((f) => f.FabricUUID === p.CurrentFabricUUID),
    }
  })
  return { outlines, fabrics }
}

function segments(path, closed = true) {
  const lines = [],
    current = [path[0]]
  for (const p of [...path.slice(1), ...(closed ? [path[0]] : [])]) {
    current.push(p)
    if (!p[2]) {
      lines.push([...smooth(current), p])
      current.splice(0, current.length - 1)
    }
  }
  return lines
}

export function editPreview({ before, after }, seamsBefore = [], seamsAfter = []) {
  const overlays = [],
    outlines = []
  for (const [phase, shapes, seams] of [
    ['before', before, seamsBefore],
    ['after', after, seamsAfter],
  ]) {
    const ghost = phase === 'before'
    for (const piece of shapes) {
      const lines = segments(piece.points)
      const points = lines.flatMap((p) => p.slice(0, -1))
      if (ghost) overlays.push({ points: [...points, points[0]], dashed: true, color: 0xd2773a })
      else outlines.push({ ...piece, points, anchors: piece.points.filter((p) => !p[2]), fabric: 0 })
      for (const internal of piece.internals)
        overlays.push({
          points: segments(internal.points, internal.closed).flat(),
          dashed: ghost,
          color: ghost ? 0xd2773a : 0x8537ae,
        })
      for (const [i, edge, forward] of seams.flat()) {
        if (i === piece.index && lines[edge]) {
          const span = lines[edge]
          overlays.push({
            points: forward ? span : [...span].reverse(),
            dashed: ghost,
            arrow: true,
            color: ghost ? 0xd2773a : 0x008567,
          })
        }
      }
    }
  }
  const result = render({ outlines, fabrics: [{ color: '#cce5ee' }], overlays })
  result.metadata.source =
    'Proposed 2D changes. Dashed orange = original, blue = proposed, purple = internal, green arrows = proposed seam direction. Spline approximation.'
  return result
}

// A schematic only. This host version has no ExportThumbnail2D API.
export function render({ outlines, fabrics, overlays = [] }) {
  const width = 1000,
    height = 760,
    padding = 44
  const image = new PNG({ width, height })
  let left = Infinity,
    right = -Infinity,
    bottom = Infinity,
    top = -Infinity
  for (const piece of [...outlines, ...overlays])
    for (const [x, y] of piece.points) {
      left = Math.min(left, x)
      right = Math.max(right, x)
      bottom = Math.min(bottom, y)
      top = Math.max(top, y)
    }
  if (!Number.isFinite(left)) throw Error('No 2D geometry to display')
  const scale = Math.min(
    (width - 2 * padding) / Math.max(1, right - left),
    (height - 2 * padding) / Math.max(1, top - bottom),
  )
  const x0 = (width - (left + right) * scale) / 2,
    y0 = (height + (top + bottom) * scale) / 2
  const px = (x, y, c) => {
    if (x >= 0 && x < width && y >= 0 && y < height)
      image.data.writeUInt32BE(c * 256 + 255, (y * width + x) * 4)
  }
  const grid = [1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500].find((n) => n * scale > 24) ?? 5000
  const near = (n) => Math.abs(n - Math.round(n / (scale * grid)) * scale * grid) < 0.5
  for (let y = 0; y < height; y++)
    for (let x = 0; x < width; x++) px(x, y, near(x - x0) || near(y - y0) ? 0xdde5ea : 0xf5f8fa)
  const legend = []
  for (const { name, index, points, anchors, fabric } of outlines) {
    if (points.length < 2) continue
    const pts = points.map(([x, y]) => [Math.round(x * scale + x0), Math.round(y0 - y * scale)])
    const edges = pts.map((p, i) => [p, pts[(i + 1) % pts.length]])
    const fill = parseInt(fabrics[fabric]?.color?.slice(1) ?? 'edf0eb', 16)
    const line = 0x18354d
    for (let y = 0; y < height; y++) {
      const cuts = []
      for (const [[a, b], [c, d]] of edges)
        if (b > y !== d > y) cuts.push(Math.round(a + ((y - b) * (c - a)) / (d - b)))
      cuts.sort((a, b) => a - b)
      for (let k = 0; k < cuts.length - 1; k += 2) for (let x = cuts[k]; x < cuts[k + 1]; x++) px(x, y, fill)
    }
    for (const [[a, b], [c, d]] of edges) {
      const steps = Math.max(1, Math.abs(c - a), Math.abs(d - b))
      for (let k = 0; k <= steps; k++) {
        const x = Math.round(a + (k * (c - a)) / steps),
          y = Math.round(b + (k * (d - b)) / steps)
        px(x, y, line)
        px(x + 1, y, line)
        px(x, y + 1, line)
      }
    }
    const marks = anchors?.map(([x, y]) => [Math.round(x * scale + x0), Math.round(y0 - y * scale)]) ?? pts
    for (const [a, b] of marks)
      for (let x = -4; x <= 4; x++)
        for (let y = -4; y <= 4; y++) {
          if (x * x + y * y <= 16) px(a + x, b + y, x * x + y * y > 6 ? line : 0xffba50)
        }
    legend.push({ index, name, firstVertexPx: pts[0] })
  }
  function stroke(a, b, c, d, color, dashed) {
    const length = Math.max(1, Math.ceil(Math.hypot(c - a, d - b)))
    for (let k = 0; k <= length; k++) {
      if (dashed && k % 10 > 4) continue
      const x = Math.round(a + ((c - a) * k) / length),
        y = Math.round(b + ((d - b) * k) / length)
      px(x, y, color)
      if (!dashed) {
        px(x + 1, y, color)
        px(x, y + 1, color)
      }
    }
  }
  for (const { points, color, dashed, arrow } of overlays) {
    const pts = points.map(([x, y]) => [x * scale + x0, y0 - y * scale])
    for (let j = 1; j < pts.length; j++) stroke(...pts[j - 1], ...pts[j], color, dashed)
    if (arrow && pts.length > 1) {
      const mid = Math.floor(pts.length / 2)
      const [a, b] = pts[mid - 1],
        [c, d] = pts[mid]
      const x = (a + c) / 2,
        y = (b + d) / 2,
        angle = Math.atan2(d - b, c - a)
      for (const delta of [-0.52, 0.52])
        stroke(x, y, x - 10 * Math.cos(angle + delta), y - 10 * Math.sin(angle + delta), color, false)
    }
  }
  return {
    bytes: PNG.sync.write(image),
    metadata: { width, height, gridMm: grid, pixelsPerMm: scale, originPx: [x0, y0], legend },
  }
}
