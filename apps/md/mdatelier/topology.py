"""Match an explicit native JSON export to the live 2D snapshot, never export on a read."""
import json
import hashlib
import math
from pathlib import Path

from .scene import page, resolve


def line_points(line):
    return [{"xy": [float(pt["Position"][k]) for k in ("x", "y")], "type": pt.get("PointType"),
             "id": pt.get("ID")} for pt in line["PointList"]]


def side(data, mapping, pieces):
    raw = data["LengthParam"]
    start, end = float(raw["fStart"]), float(raw["fEnd"])
    i = mapping.get(data["ShapeID"])
    result = {"shapeId": data["ShapeID"], "pattern": i, "start": start, "end": end,
              "direction": data.get("Direction"), "edge": None}
    if i is None or not (0 <= start <= 1 and 0 <= end <= 1):
        return result
    edges = pieces[i]["edges"]
    perimeter = sum(e["mm"] for e in edges)
    if perimeter <= 0:
        return result
    # Native endpoints are fractions of accumulated arc length, usually printed
    # with six significant digits. A subspan or a span over a corner is not a full edge.
    lo, hi = sorted((start * perimeter, end * perimeter))
    tol = max(0.005, perimeter * 0.000002)
    cursor = 0
    matches = []
    for e in edges:
        right = cursor + e["mm"]
        if abs(cursor - lo) <= tol and abs(right - hi) <= tol and e["mm"] > 2 * tol:
            matches.append(e)
        cursor = right
    if len(matches) == 1:
        result.update(edge=matches[0]["index"], mm=matches[0]["mm"])
    return result


def match(raw, scene):
    pieces = scene["patterns"]
    groups = raw["SeamLinePairGroupList"]
    if len(pieces) != len(raw["PatternList"]) or len(groups) != scene["seamCount"]:
        raise ValueError("Live piece or seam count differs from JSON")
    shapes, mapping = [], {}
    for i, (p, shape) in enumerate(zip(pieces, raw["PatternList"])):
        lines = shape["ShapeInfo"]["LineList"]
        if (not shape["ID"] or shape["ID"] in mapping or shape["Name"] != p["name"] or
                (p.get("uuid") and shape["ID"] != p["uuid"]) or
                len(lines) != len(p["edges"]) or len(lines) != len(p["points"]) or not lines):
            raise ValueError(f"Cannot bind JSON shape {i} to live geometry")
        mapping[shape["ID"]] = i
        outline = []
        for j, line in enumerate(lines):
            pts = line_points(line)
            if (len(pts) < 2 or p["edges"][j]["index"] != j or
                    any(not math.dist(pts[k]["xy"], p["points"][(j + off) % len(lines)]) <= 0.02
                        for k, off in [(0, 0), (-1, 1)])):
                raise ValueError(f"JSON endpoint mismatch on shape {i}, edge {j}")
            outline.append({"edge": j, "id": line.get("ID"), "points": pts, "mm": p["edges"][j]["mm"]})
        protected = [key for key in ("ButtonHeadList", "ButtonHoleList", "NotchList", "AnnotationList",
                                      "IsHalfSymmetric") if shape.get(key)]
        if shape["ShapeInfo"].get("IsSlashed") or not shape.get("IsClosed", True):
            protected.append("nonstandard outline")
        if shape.get("strSuperImposeSide", "None") != "None":
            protected.append("superimpose")
        if p.get("topstitchCount") or p.get("linkedPatterns") or p.get("trim") or p.get("seamlessBlock"):
            protected.append("topstitch, linked or special piece")
        if any(s.get("OriginPatternID")==shape["ID"] and s.get("SymmetricPatternID") not in (None, "None")
               for s in raw.get("SymmetricDataList", [])):
            protected.append("symmetry")
        if any(s.get("OriginPatternID")==shape["ID"] and s.get("InstancePatternIDArray")
               for s in raw.get("InstanceDataList", [])):
            protected.append("instances")
        if any(pt.get("GradingRuleID", -1) != -1 for line in lines for pt in line["PointList"]):
            protected.append("grading rules")
        shapes.append({"index": i, "ref": p["ref"], "name": p["name"], "shapeId": shape["ID"],
                       "rebuildBlockers": protected,
                       "lines": outline, "internals": shape.get("InternalLineList", []),
                       "notches": shape.get("NotchList", [])})
    seams, complete = [], True
    for index, g in enumerate(groups):
        if scene.get("seamGroups"):
            name = scene["seamGroups"][index].get("name")
            if name and name != g.get("Name"):
                raise ValueError("Seam group order differs from live scene")
        pairs = []
        for link in g["PairList"]:
            a, b = [side(link[k], mapping, pieces) for k in ("First", "Second")]
            if a["edge"] is None or b["edge"] is None:
                complete = False
            pairs.append({"a": a, "b": b})
        seams.append({"index": index, "name": g.get("Name"), "fold": g.get("FoldData"), "pairs": pairs,
                      "turned": g.get("bIsTurned", False)})
        if not pairs:
            complete = False
    return {"patterns": shapes, "seams": seams, "fullEdgesResolved": complete}


def capture(artifact, scene, revision):
    path = Path(artifact["path"])
    with path.open("rb") as stream:
        blob = stream.read(16 * 1024 * 1024 + 1)
    if len(blob) > 16 * 1024 * 1024 or hashlib.sha256(blob).hexdigest() != artifact["sha256"]:
        raise ValueError("Native JSON exceeds 16 MiB or failed verification")
    data = match(json.loads(blob), scene)
    return {**data, "exportId": artifact["id"], "sha256": artifact["sha256"], "revision": revision}


def read_topology(cache, scene, args):
    if not cache:
        return {"available": False, "reason": "Use md_export format=json on the current revision, then inspect again."}
    key = args.get("section", "patterns")
    items = cache["patterns" if key == "internals" else key]
    if "pattern" in args:
        i = resolve(scene["patterns"], args["pattern"])
        if key in ("patterns", "internals"):
            items = [items[i]]
        else:
            items = [g for g in items if any(i in (p["a"]["pattern"], p["b"]["pattern"]) for p in g["pairs"])]
    if key == "internals":
        items = [{"pattern": p["index"], "index": i, "id": item.get("ID"),
                  "closed": item.get("IsClosed"), "type": item.get("ShapeType"), "fold": item.get("FoldData"),
                  "lines": [{"id": line.get("ID"), "points": line_points(line)} for line in item["LineList"]]}
                 for p in items for i, item in enumerate(p["internals"])]
    items, pagination = page(items, args)
    return {"available": True, "source": "verified JSON snapshot", "exportId": cache["exportId"],
            "sha256": cache["sha256"], "fullEdgesResolved": cache["fullEdgesResolved"], key: items, **pagination}
