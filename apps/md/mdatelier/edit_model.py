"""Revision-local edit model. Native indices are resolved before a new piece is built."""

from copy import deepcopy
import math
import uuid

from .geometry import check_internal
from .policy import check, outline, valid, numeric
from .scene import resolve


def token():
    return "new_" + uuid.uuid4().hex


def node(xy, key=None):
    check(isinstance(xy, list) and len(xy) == 2 and all(valid("mm", n) for n in xy), "Invalid x,y in mm")
    return {"id": key or token(), "xy": list(xy)}


def points_of(piece):
    return [v for e in piece["edges"] for v in [e["start"], *e["controls"]]]


def coordinates(piece):
    return [
        pt["xy"] + ([2] if j else [])
        for e in piece["edges"]
        for j, pt in enumerate([e["start"], *e["controls"]])
    ]


def internal_path(shape):
    lines = shape["LineList"]
    check(lines and all(len(line["PointList"]) >= 2 for line in lines), "Malformed internal geometry")
    pts = []
    for line in lines:
        for j, p in enumerate(line["PointList"][:-1]):
            pts.append([p["Position"]["x"], p["Position"]["y"]] + ([2] if j else []))
    if not shape["IsClosed"]:
        last = lines[-1]["PointList"][-1]["Position"]
        pts.append([last["x"], last["y"]])
    return pts


def defaults(fold):
    return not fold or (
        fold.get("iAngle") == 180 and fold.get("iStrength") == 5 and fold.get("bRenderFolded", True)
    )


def model(topology):
    check(topology, "First run md_export format=json and use its returned revision for md_edit.")
    check(topology["fullEdgesResolved"], "Partial or unresolved seam spans cannot be rewritten safely")
    pieces, groups = {}, []
    for shape in topology["patterns"]:
        edges, internals = [], []
        blocked = list(shape["rebuildBlockers"])
        for line in shape["lines"]:
            pts = line["points"]
            if any(p.get("type") != "Polyline" for p in pts[1:-1]) or pts[0].get("type") != "Straight":
                blocked.append("unsupported curve type")
            edges.append(
                {
                    "id": line["id"],
                    "start": node(pts[0]["xy"], pts[0]["id"]),
                    "controls": [node(pt["xy"], pt["id"]) for pt in pts[1:-1]],
                }
            )
        check(
            all(e["id"] for e in edges) and len({e["id"] for e in edges}) == len(edges),
            "Missing or ambiguous native edge IDs",
        )
        for shape_line in shape["internals"]:
            if (
                shape_line.get("ShapeType") != 1
                or not defaults(shape_line.get("FoldData"))
                or any(
                    v.get("PointType") not in ("Straight", "Polyline")
                    for ln in shape_line["LineList"]
                    for v in ln["PointList"]
                )
            ):
                blocked.append("special internal shape or custom fold")
            internals.append(
                {
                    "id": shape_line["ID"],
                    "closed": shape_line["IsClosed"],
                    "points": internal_path(shape_line),
                }
            )
        pieces[shape["index"]] = {
            "name": shape["name"],
            "edges": edges,
            "internals": internals,
            "origin": shape["index"],
            "blocked": blocked,
        }
    for g in topology["seams"]:
        check(len(g["pairs"]) == 1, "Multi-pair seams require native editing")
        pair = g["pairs"][0]
        sides = []
        for side in [pair["a"], pair["b"]]:
            i = side["pattern"]
            sides.append([i, pieces[i]["edges"][side["edge"]]["id"], side["direction"]])
        groups.append(
            {
                "id": g["name"],
                "original": g["index"],
                "sides": sides,
                "blocked": g.get("turned") or not defaults(g["fold"]),
            }
        )
    return pieces, groups


def locate(items, target, label):
    if type(target) is int and 0 <= target < len(items):
        return target
    if isinstance(target, str) and target:
        hits = [i for i, x in enumerate(items) if x["id"] == target]
        if len(hits) == 1:
            return hits[0]
    raise ValueError(f"Unknown or ambiguous {label} index or ID")


def validate_type(kind, v):
    if kind == "piece":
        return type(v) in (int, str, dict)
    if kind == "pieces":
        return isinstance(v, list) and 1 <= len(v) <= 32
    if kind == "target":
        return valid("index", v) or (isinstance(v, str) and 0 < len(v) <= 256)
    if kind == "xy":
        return isinstance(v, list) and len(v) == 2 and all(valid("mm", x) for x in v)
    if kind == "controls":
        return isinstance(v, list) and len(v) <= 64 and all(validate_type("xy", xy) for xy in v)
    if kind == "ratio":
        return numeric(v, 0, 1) and 0 < v < 1
    if kind == "degrees":
        return numeric(v, -360, 360)
    if kind == "scale":
        return numeric(v, 0.01, 100)
    if kind == "axis":
        return v in ("x", "y")
    if kind == "side":
        return v in ("a", "b", "both")
    return valid(kind, v)


def normalize(catalog, operations, scene):
    check(isinstance(operations, list) and 1 <= len(operations) <= 32, "Expected 1–32 edits")
    ops = deepcopy(operations)
    for op in ops:
        check(isinstance(op, dict) and isinstance(op.get("op"), str) and op["op"] in catalog, "Unknown edit")
        fields = catalog[op["op"]]["fields"]
        check(op.keys() - {"op"} <= {k.rstrip("?") for k in fields}, "Unexpected edit field")
        for field, typ in fields.items():
            k = field.rstrip("?")
            if k not in op and field.endswith("?"):
                continue
            check(k in op and validate_type(typ, op[k]), f"Invalid {op['op']} field {k}")
            if typ == "piece":
                op[k] = resolve(scene["patterns"], op[k])
            if typ == "pieces":
                op[k] = [resolve(scene["patterns"], sel) for sel in op[k]]
                check(len(set(op[k])) == len(op[k]), "Repeated transform target")
    return ops


def moved(xy, op):
    absolute = "to" in op
    check(absolute != ("dx" in op or "dy" in op), "Choose to or dx/dy")
    return list(op["to"]) if absolute else [xy[0] + op.get("dx", 0), xy[1] + op.get("dy", 0)]


def transform_fn(op, coords):
    check(coords, "Empty transform")
    base = op.get("pivot") or [(min(axis) + max(axis)) / 2 for axis in zip(*coords)]
    sx, sy = op.get("scaleX", 1), op.get("scaleY", 1)
    if op.get("mirror") == "x":
        sx *= -1
    if op.get("mirror") == "y":
        sy *= -1
    a = math.radians(op.get("degrees", 0))
    c, s = math.cos(a), math.sin(a)
    dx, dy = op.get("dx", 0), op.get("dy", 0)

    def transform(pt):
        x, y = (pt[0] - base[0]) * sx, (pt[1] - base[1]) * sy
        return [round(base[0] + dx + x * c - y * s, 6), round(base[1] + dy + x * s + y * c, 6), *pt[2:]]

    return transform


def transformed(p, fn, mirror, seams, index):
    for v in points_of(p):
        v["xy"] = fn(v["xy"])
    for item in p["internals"]:
        item["points"] = [fn(pt) for pt in item["points"]]
    if mirror:
        # Keep the first corner and the face orientation. The same physical
        # edge now runs in the opposite direction, including its curve points.
        edges = p["edges"]
        p["edges"] = [
            {
                "start": edges[(j + 1) % len(edges)]["start"],
                "id": edges[j]["id"],
                "controls": list(reversed(edges[j]["controls"])),
            }
            for j in reversed(range(len(edges)))
        ]
        for g in seams:
            for side in g["sides"]:
                if side[0] == index:
                    side[2] = not side[2]


def modify_outline(piece, op):
    kind = op["op"]
    edges = piece["edges"]
    if kind in ("vertex.move", "vertex.remove"):
        j = locate([e["start"] for e in edges], op["vertex"], "vertex")
        if kind == "vertex.move":
            v = edges[j]["start"]
            v["xy"] = moved(v["xy"], op)
        else:
            check(len(edges) > 3, "At least three corners required")
            edges[j - 1]["controls"].extend(edges[j]["controls"])
            edges[j - 1]["id"] = token()
            del edges[j]
        return
    j = locate(edges, op["edge"], "edge")
    e = edges[j]
    controls = e["controls"]
    a, b = e["start"]["xy"], edges[(j + 1) % len(edges)]["start"]["xy"]
    t = op.get("t", 0.5)
    interpolated = [x + (y - x) * t for x, y in zip(a, b)]
    if kind == "vertex.insert":
        check(sum(k in op for k in ("control", "t", "to")) <= 1, "Choose control, to or t")
        if controls:
            check("control" in op, "To split a curve, promote one existing control point")
            n = locate(controls, op["control"], "control")
            start, tail = controls[n], controls[n + 1 :]
            e["controls"] = controls[:n]
        else:
            check("control" not in op, "No control on straight edge")
            start, tail = node(op.get("to", interpolated)), []
        e["id"] = token()
        edges.insert(j + 1, {"id": token(), "start": start, "controls": tail})
    elif kind == "curve.set":
        e["controls"] = [node(pt) for pt in op["controls"]]
    elif kind == "curve.bend":
        length = math.dist(a, b)
        check(length > 0, "Cannot bend a zero-length chord")
        h = op["offsetMm"] / length
        e["controls"] = [node([interpolated[0] - (b[1] - a[1]) * h, interpolated[1] + (b[0] - a[0]) * h])]
    elif kind == "curve.insert":
        index = op.get("index", len(controls))
        check(index <= len(controls), "Invalid insertion index")
        controls.insert(index, node(op["to"]))
    elif kind in ("curve.move", "curve.remove"):
        index = locate(controls, op["control"], "control")
        if kind == "curve.remove":
            del controls[index]
        else:
            controls[index]["xy"] = moved(controls[index]["xy"], op)
    else:
        raise ValueError("Unsupported outline operation")


def modify_internal(piece, op):
    items, kind = piece["internals"], op["op"]
    if kind == "internal.create":
        items.append({"id": token(), "points": deepcopy(op["points"]), "closed": op.get("closed", False)})
        return
    n = locate(items, op["internal"], "internal")
    item = items[n]
    if kind == "internal.remove":
        del items[n]
    elif kind == "internal.set":
        check("points" in op or "closed" in op, "Nothing to change")
        for field in ("points", "closed"):
            if field in op:
                item[field] = deepcopy(op[field])
    else:
        if kind in ("internal.copy", "internal.move"):
            check(op.get("dx") or op.get("dy"), "Nonzero internal line displacement required")
        if kind == "internal.copy":
            item = {**deepcopy(item), "id": token()}
            items.append(item)
        fn = transform_fn(op, [pt[:2] for pt in item["points"]])
        item["points"] = [fn(pt) for pt in item["points"]]


def validate_piece(piece):
    ring = coordinates(piece)
    check(len(ring) <= 128, "Too many outline points to reconstruct safely")
    outline(ring, True)
    check(len(piece["internals"]) <= 128, "Too many internal lines")
    seen = set()
    for item in piece["internals"]:
        pts = item["points"]
        check(valid("polyline", pts), "Invalid internal line size")
        outline(pts, item["closed"])
        path = tuple((p[0], p[1], p[2] if len(p) > 2 else 0) for p in pts)
        key = (item["closed"], min(path, path[::-1]))
        check(key not in seen, "Duplicate internal path")
        seen.add(key)
        check_internal([p[:2] for p in ring], pts, item["closed"], approximate=True)
    return any(len(pt) == 3 for pt in ring) or any(
        len(pt) == 3 and pt[2] for item in piece["internals"] for pt in item["points"]
    )


def pair_indices(pieces, group):
    result = []
    for i, key, forward in group["sides"]:
        check(i in pieces, "Seam refers to removed piece")
        result.append(
            (i, locate(pieces[i]["edges"], key, "sewn edge, detach before splitting or merging"), forward)
        )
    return result
