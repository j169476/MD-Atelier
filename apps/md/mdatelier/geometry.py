"""2D millimetres. Use MD arc lengths and areas even when only corners are visible."""
import math

from .scene import resolve


def segment(a, b, p):
    return abs(math.dist(a, p) + math.dist(b, p) - math.dist(a, b)) <= 1e-9


def inside(ring, p):
    hit = False
    x, y = p
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if segment(a, b, p):
            return True
        if (a[1] > y) != (b[1] > y) and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            hit = not hit
    return hit


def check_internal(ring, points, closed, curved=False, dimensions=None, approximate=False):
    if not ring:
        raise ValueError("Missing outline for internal line")
    xy = [p[:2] for p in points]
    if dimensions:
        for axis, size in enumerate(("widthMm", "heightMm")):
            extent = [v[axis] for v in ring + xy]
            if max(extent) - min(extent) > dimensions[size] + 0.02:
                raise ValueError("Internal line outside native pattern bounds")
    if not approximate and (curved or any(len(p) > 2 and p[2] for p in points)):
        raise ValueError("Cannot prove containment for curves. For an approximate check only, "
                         "use md_export format=json and curvePolicy=controlPolygon.")
    if not all(inside(ring, p) for p in xy):
        raise ValueError("Internal line outside pattern")
    # Split at boundary crossings, including exact vertex touches and collinear
    # sections. Testing just endpoints or a single midpoint misses concave notches.
    for p, q in zip(xy, xy[1:] + (xy[:1] if closed else [])):
        dx, dy = q[0] - p[0], q[1] - p[1]
        cuts = {0.0, 1.0}
        for a, b in zip(ring, ring[1:] + ring[:1]):
            ex, ey = b[0] - a[0], b[1] - a[1]
            ax, ay = a[0] - p[0], a[1] - p[1]
            det = dx * ey - dy * ex
            if abs(det) > 1e-10:
                t, u = (ax * ey - ay * ex) / det, (ax * dy - ay * dx) / det
                if 0 < t < 1 and -1e-9 <= u <= 1 + 1e-9:
                    cuts.add(t)
            elif segment(p, q, a):
                cuts.add((ax * dx + ay * dy) / (dx * dx + dy * dy))
        cuts = sorted(cuts)
        for lo, hi in zip(cuts, cuts[1:]):
            t = (lo + hi) / 2
            if not inside(ring, [p[0] + dx * t, p[1] + dy * t]):
                raise ValueError("Internal line crosses outside pattern")


def curved_outline(piece):
    points = piece.get("points", [])
    if len(points) != len(piece["edges"]) or not points:
        return True
    return any(("type" in edge and "straight" not in edge["type"].lower()) or
               abs(math.dist(points[i], points[(i + 1) % len(points)]) - edge["mm"]) > 0.01
               for i, edge in enumerate(piece["edges"]))


def bounds(piece):
    points = piece["points"]
    if not points:
        raise ValueError("No 2D corners")
    x, y = zip(*points)
    result = {"cornerMin": [min(x), min(y)], "cornerMax": [max(x), max(y)]}
    if piece.get("bounds"):
        return {**result, **piece["bounds"], "source": "GetBoundingBoxOfPattern"}
    return {**result, "widthMm": max(x) - min(x), "heightMm": max(y) - min(y),
            "source": "corner extents", "approximate": curved_outline(piece)}


def measure(scene, args):
    pieces = scene["patterns"]

    def piece(sel):
        return pieces[resolve(pieces, sel)]

    def point(arg):
        if isinstance(arg, list):
            if len(arg) == 2 and all(type(v) in (int, float) and math.isfinite(v) for v in arg):
                return arg
            raise ValueError("Invalid coordinates")
        p = piece(arg["pattern"])
        i = arg["point"]
        if type(i) is not int or not 0 <= i < len(p["points"]):
            raise ValueError("Point index out of range")
        return p["points"][i]

    def chain(group):
        p = piece(group["pattern"])
        lookup = {e["index"]: e["mm"] for e in p["edges"]}
        indices = group["edges"]
        if not indices or len(set(indices)) != len(indices) or not all(i in lookup for i in indices):
            raise ValueError("Invalid or repeated edge index")
        lengths = [lookup[i] for i in indices]
        return {"pattern": p["index"], "edges": indices, "lengthsMm": lengths, "mm": round(sum(lengths), 4)}

    kind = args["kind"]
    if kind in ("distance", "angle"):
        pts = [point(x) for x in args["points"]]
        if len(pts) != (2 if kind == "distance" else 3):
            raise ValueError("Distance takes two points, angle takes three with the vertex second")
        result = {"points": pts, "source": "2D coordinates"}
        if kind == "distance":
            return {**result, "mm": round(math.dist(*pts), 6)}
        a, b, c = pts
        u, v = tuple(x-y for x, y in zip(a, b)), tuple(x-y for x, y in zip(c, b))
        if not math.hypot(*u) or not math.hypot(*v):
            raise ValueError("Undefined angle at coincident points")
        angle = math.atan2(abs(u[0]*v[1]-u[1]*v[0]), u[0]*v[0]+u[1]*v[1])
        return {**result, "degrees": round(math.degrees(angle), 6)}
    if kind == "compare":
        a, b = chain(args["a"]), chain(args["b"])
        tolerance = args.get("toleranceMm", 1)
        delta = round(a["mm"] - b["mm"], 4)
        return {"a": a, "b": b, "deltaMm": delta, "absoluteMm": abs(delta), "toleranceMm": tolerance,
                "withinTolerance": abs(delta) <= tolerance, "source": "MD arc lengths"}
    p = piece(args["pattern"])
    result = {"pattern": p["index"], "ref": p["ref"], "source": "MD arc lengths"}
    if kind == "edges":
        return {**result, **chain(args)}
    if kind == "edge":
        return {**result, **chain({"pattern": p["index"], "edges": [args["edge"]]})}
    if kind == "perimeter":
        return {**result, "mm": round(sum(e["mm"] for e in p["edges"]), 4)}
    if kind == "area":
        return {**result, "areaMm2": p["areaMm2"], "source": "GetPatternPieceArea"}
    if kind == "bounds":
        return {**result, **bounds(p)}
    raise ValueError("Unknown measurement")
